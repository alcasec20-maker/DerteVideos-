/* DerteVideos — AI Cinema Studio UI (mobile-first, Apple-style). Shares helpers/state with app.js.
   Every value shown comes from the API; nothing is invented. Unknown values render as indeterminate. */
"use strict";

/* ------------------------------------------------------------------ icons (SVG, stroke) */
const ICONS = {
  home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V20h5v-6h4v6h5V9.5"/>',
  projects: '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M3 9h18M8 4v5M16 4v5"/>',
  create: '<path d="M12 5v14M5 12h14"/>',
  library: '<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
  bell: '<path d="M6 8a6 6 0 1 1 12 0c0 7 3 8 3 8H3s3-1 3-8"/><path d="M10.3 21a1.9 1.9 0 0 0 3.4 0"/>',
  back: '<path d="M15 18l-6-6 6-6"/>', chev: '<path d="M9 18l6-6-6-6"/>', close: '<path d="M18 6 6 18M6 6l12 12"/>',
  film: '<rect x="2" y="4" width="20" height="16" rx="3"/><path d="M7 4v16M17 4v16M2 9h5M2 15h5M17 9h5M17 15h5"/>',
  play: '<path d="M7 4.5v15l13-7.5z"/>',
  prev: '<path d="M19 20 9 12l10-8zM5 19V5"/>', next: '<path d="m5 4 10 8-10 8zM19 5v14"/>',
  stepb: '<path d="M15 18l-6-6 6-6"/>', stepf: '<path d="M9 18l6-6-6-6"/>',
  sparkle: '<path d="M12 3l1.8 4.7L18.5 9.5 13.8 11.3 12 16l-1.8-4.7L5.5 9.5l4.7-1.8z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  download: '<path d="M12 4v12M7 11l5 5 5-5M5 20h14"/>', upload: '<path d="M12 20V8M7 13l5-5 5 5M5 4h14"/>',
  wallet: '<rect x="3" y="6" width="18" height="14" rx="3"/><path d="M3 10h18M16 15h2"/>',
  plug: '<path d="M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0zM12 18v4"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  check: '<path d="M20 6 9 17l-5-5"/>', alert: '<path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>', layers: '<path d="m12 3 9 5-9 5-9-5z"/><path d="m3 13 9 5 9-5"/>',
  wand: '<path d="M15 4V2M15 16v-2M8 9h2M20 9h2M17.8 11.8 19 13M15 9h.01M17.8 6.2 19 5M3 21l9-9M12.2 6.2 11 5"/>',
  edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>', image: '<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="9" cy="9" r="2"/><path d="m21 15-5-5L5 21"/>',
  music: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>', mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0M12 17v5"/>',
  brain: '<path d="M9 3a3 3 0 0 0-3 3 3 3 0 0 0-2 5 3 3 0 0 0 2 5 3 3 0 0 0 3 3h1V3zM15 3a3 3 0 0 1 3 3 3 3 0 0 1 2 5 3 3 0 0 1-2 5 3 3 0 0 1-3 3h-1V3z"/>',
  book: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5z"/>', pen: '<path d="M12 19l7-7 3 3-7 7zM18 13l-1.5-7.5L2 2l3.5 14.5L13 18z"/>',
  camera: '<path d="M23 7l-7 5 7 5z"/><rect x="1" y="5" width="15" height="14" rx="2"/>', box: '<path d="M21 8 12 3 3 8v8l9 5 9-5z"/><path d="m3 8 9 5 9-5M12 13v8"/>',
  scissors: '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M20 4 8.1 15.9M14.5 14.5 20 20M8.1 8.1 12 12"/>',
  target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>', shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
  palette: '<circle cx="12" cy="12" r="9"/><circle cx="7.5" cy="10.5" r="1"/><circle cx="12" cy="7.5" r="1"/><circle cx="16.5" cy="10.5" r="1"/><path d="M12 21a3 3 0 0 1 0-6h2"/>',
  refresh: '<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>',
  yt: '<rect x="2" y="5" width="20" height="14" rx="4"/><path d="m10 9 5 3-5 3z"/>', logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
};
const icon = (n, cls = "") => `<svg class="ic ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n] || ""}</svg>`;

const money = (v) => (v == null ? "—" : (+v > 0 && +v < 0.01) ? "< 0,01 US$" : new Intl.NumberFormat("es-ES", { style: "currency", currency: "USD", maximumFractionDigits: 2 }).format(+v || 0));
const eur = (v) => new Intl.NumberFormat("es-ES", { style: "currency", currency: "EUR", maximumFractionDigits: 0 }).format(+v || 0);
const dur = (s) => { if (s == null) return "—"; s = Math.round(s); const m = Math.floor(s / 60); return m ? `${m}:${String(s % 60).padStart(2, "0")}` : `${s} s`; };
const elapsed = (a, b) => { const s = Math.max(0, ((b ? new Date(b) : new Date()) - new Date(a)) / 1000); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return h ? `${h} h ${m} min` : m ? `${m} min` : `${Math.round(s)} s`; };


const PSTATUS = { planning: ["info", "Planificando"], running: ["info", "En producción"], assembling: ["info", "Montaje final"], needs_input: ["warn", "Necesita tu intervención"],
  completed: ["ok", "Terminado"], failed: ["err", "Error"], cancelled: ["", "Cancelado"], paused: ["", "En pausa"] };
function prodStatus(p) {
  const mk = p.market_status || p.market?.status;
  if (["running", "planning"].includes(p.status) && mk === "awaiting") return ["ai-c", "Revisa el análisis de mercado"];
  if (["running", "planning"].includes(p.status) && ["running", "queued"].includes(mk)) return ["ai-c", "Análisis de mercado"];
  if (p.status === "cancelled" && mk === "rejected") return ["", "Descartado tras el análisis"];
  const art = p.art_status || p.art?.status;
  if (["running", "planning"].includes(p.status) && art === "awaiting") return ["ai-c", "Elige el estilo visual"];
  if (["running", "planning"].includes(p.status) && ["generating", "queued"].includes(art)) return ["ai-c", "Dirección artística"];
  return PSTATUS[p.status] || ["", p.status];
}

/* ------------------------------------------------------------------ shell */
function isProdView() { return ["home", "create", "projects", "production", "watch", "library", "settings", "providers", "intel"].includes(S.view); }
function prodActive() { return ["production", "home"].includes(S.view) && S.prod && ["planning", "running", "assembling"].includes(S.prod.production.status); }

const NAV = [["home", "Inicio", "#/"], ["projects", "Proyectos", "#/projects"], ["create", "Crear", "#/create"], ["library", "Biblioteca", "#/library"], ["settings", "Ajustes", "#/settings"]];
function navActive(k) {
  if (k === "projects") return ["projects", "production", "watch"].includes(S.view);
  if (k === "settings") return ["settings", "providers"].includes(S.view);
  return S.view === k;
}

function appShell(v) {
  const unread = (S.notes || []).filter((n) => !n.read_at).length;
  return `<div class="app">
    <aside class="sidebar" aria-label="Navegación">
      <div class="brand"><div class="brand-mark"></div><div>DerteVideos<small>AI Cinema Studio</small></div></div>
      <a class="btn primary block side-create" href="#/create">${icon("film")}Nueva producción</a>
      ${NAV.filter(([k]) => k !== "create").map(([k, l, h]) => `<a class="side-link ${navActive(k) ? "active" : ""}" href="${h}">${icon(k)}${l}</a>`).join("")}
      <a class="side-link ${S.view === "intel" ? "active" : ""}" href="#/intel">${icon("brain")}Inteligencia</a>
      <a class="side-link ${["editor", "project", "projects-legacy"].includes(S.view) ? "active" : ""}" href="#/editor">${icon("scissors")}Editor avanzado</a>
      ${(S.prodsSide || []).length ? `<div class="side-label">Recientes</div>` + S.prodsSide.slice(0, 5).map((p) => `<a class="side-link" href="#/${p.status === "completed" ? "watch" : "production"}/${p.id}" title="${esc(p.title || p.command)}">${icon("film", "sm")}<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(p.title || p.command)}</span></a>`).join("") : ""}
      <div class="side-foot">${esc(S.user.email)}<br><span class="dim">Atajos: <kbd>N</kbd> nueva · <kbd>L</kbd> biblioteca · <kbd>P</kbd> proyectos</span></div>
    </aside>
    <main class="main" id="main">
      <header class="topbar">
        ${v.back ? `<a class="icon-btn back" href="${v.back}" aria-label="Atrás">${icon("back")}</a>` : ""}
        <h1>${v.title}</h1>
        ${v.actions || ""}
        <button class="icon-btn" id="bell" aria-label="Notificaciones${unread ? ` (${unread} sin leer)` : ""}">${icon("bell")}${unread ? `<span class="dot"></span>` : ""}</button>
      </header>
      <div class="content ${v.wide ? "wide" : ""}">${v.html}</div>
    </main>
    <nav class="tabbar" aria-label="Navegación principal">
      ${NAV.map(([k, l, h]) => k === "create" ? `<a class="tab-create" href="${h}" aria-label="Crear nueva producción">${icon("film")}</a>`
        : `<a class="tab ${navActive(k) ? "active" : ""}" href="${h}" ${navActive(k) ? 'aria-current="page"' : ""}>${icon(k)}<span>${l}</span></a>`).join("")}
    </nav>
  </div>`;
}

/* ------------------------------------------------------------------ sheets */
let sheetCleanup = null;
function openSheet(title, body, onMount, opts = {}) {
  closeSheet(true);
  const root = $("#sheet-root");
  root.innerHTML = `<div class="sheet-backdrop" data-close></div>
    <div class="sheet" role="dialog" aria-modal="true" aria-label="${esc(title)}"><div class="grab"></div>
      <div class="sheet-head"><h3>${esc(title)}</h3><button class="icon-btn" data-close aria-label="Cerrar">${icon("close", "sm")}</button></div>
      <div class="sheet-body">${body}</div></div>`;
  requestAnimationFrame(() => { root.querySelector(".sheet-backdrop")?.classList.add("on"); root.querySelector(".sheet")?.classList.add("on"); });
  root.querySelectorAll("[data-close]").forEach((el) => (el.onclick = () => closeSheet()));
  const sh = root.querySelector(".sheet");
  let y0 = null;   // swipe down on the grabber to dismiss
  sh.querySelector(".grab").addEventListener("touchstart", (e) => (y0 = e.touches[0].clientY), { passive: true });
  sh.querySelector(".grab").addEventListener("touchend", (e) => { if (y0 != null && e.changedTouches[0].clientY - y0 > 60) closeSheet(); y0 = null; });
  sheetCleanup = opts.onClose || null;
  if (onMount) onMount(sh);
}
function closeSheet(immediate) {
  const root = $("#sheet-root");
  if (!root || !root.firstChild) return;
  if (sheetCleanup) { const f = sheetCleanup; sheetCleanup = null; f(); }
  if (immediate) { root.innerHTML = ""; return; }
  root.querySelector(".sheet")?.classList.remove("on"); root.querySelector(".sheet-backdrop")?.classList.remove("on");
  setTimeout(() => { root.innerHTML = ""; if (S.pendingRender) { S.pendingRender = false; softRender(); } }, 260);
}
function sheetOpen() { return !!$("#sheet-root")?.firstChild; }

function notesSheet() {
  const list = (S.notes || []).length ? `<div class="list">${S.notes.map((n) => `<a class="list-row" href="${esc(n.link || "#/")}" data-close-sheet>
      <span class="lic">${icon(n.kind?.includes("fail") ? "alert" : n.kind?.includes("art") ? "palette" : "bell", "sm")}</span>
      <span class="grow"><span class="t" style="display:block">${esc(n.title)}</span><span class="s" style="display:block;white-space:normal">${esc(n.body)}</span></span><span class="dim" style="font-size:12px">${ago(n.created_at)}</span></a>`).join("")}</div>`
    : `<div class="empty"><div class="em-ic">${icon("bell")}</div><h3>Sin avisos</h3><p>Te avisaremos cuando una producción necesite tu aprobación o termine.</p></div>`;
  openSheet("Notificaciones", list, (sh) => sh.querySelectorAll("[data-close-sheet]").forEach((a) => a.addEventListener("click", () => closeSheet())));
  api("/api/notifications/read", { method: "POST" }).then(() => { S.notes.forEach((n) => (n.read_at = n.read_at || "now")); const d = $("#bell .dot"); if (d) d.remove(); }).catch(() => {});
}

/* ------------------------------------------------------------------ data loading */
async function loadProdView(r) {
  const v = r.name === "providers" ? "settings" : r.name;
  S.view = v;
  if (v !== "production") liveDisconnect();
  if (v === "home") {
    [S.prods, S.budget, S.provs, S.lib] = await Promise.all([api("/api/productions"), api("/api/budget"), api("/api/providers"),
      api("/api/library?limit=8").catch(() => null)]);
    S.health = await fetch("/healthz").then((x) => x.ok).catch(() => false);
  } else if (v === "create") {
    if (!S.budget) S.budget = await api("/api/budget").catch(() => null);
  } else if (v === "projects") {
    S.prods = await api("/api/productions");
  } else if (v === "production" || v === "watch") {
    if (!S.prod || S.prod.production.id !== r.id) { S.sel = null; S.frameT = null; S.live = { events: [] }; S.artPick = null; }
    S.prod = await api(`/api/productions/${r.id}`);
    if (v === "production") liveConnect(r.id);
  } else if (v === "library") {
    S.libOffset = 0;
    const q = encodeURIComponent(S.libQ || ""), k = S.libKind || "";
    [S.lib, S.acq] = await Promise.all([api(`/api/library?q=${q}&kind=${k}&limit=48`), api("/api/acquisitions")]);
  } else if (v === "settings") {
    [S.provs, S.budget] = await Promise.all([api("/api/providers"), api("/api/budget")]);
  } else if (v === "intel") {
    await loadIntel();
  }
  if (v === "watch") S.perf = await api(`/api/productions/${r.id}/performance`).catch(() => null);
  if (S.prods) S.prodsSide = S.prods.slice(0, 5);
}

function prodView() {
  return { home: homeView, create: createView, projects: projectsView, production: productionView, watch: watchView, library: libraryView, settings: settingsView, intel: intelView }[S.view]();
}

/* ------------------------------------------------------------------ live events (SSE) */
let es = null, esFor = null, liveTimer = null;
function liveConnect(id) {
  if (esFor === id && es) return;
  liveDisconnect();
  if (!window.EventSource) return;     // polling fallback in app.js
  esFor = id;
  es = new EventSource(`/api/productions/${id}/events?after=${S.prod?.last_event_id || 0}`);
  es.addEventListener("production", () => { clearTimeout(liveTimer); liveTimer = setTimeout(liveRefresh, 500); });
  es.onopen = () => { S.live = S.live || {}; S.live.connected = true; updateLiveDot(); };
  es.onerror = () => { if (S.live) S.live.connected = false; updateLiveDot(); };   // EventSource reconnects with Last-Event-ID
}
function liveDisconnect() { if (es) { es.close(); es = null; esFor = null; } }
function updateLiveDot() { const d = $("#livedot"); if (d) d.className = "live-dot" + (S.live?.connected ? " on" : ""); }
async function liveRefresh() {
  if (S.view !== "production" || !S.prod) return;
  let next;
  try { next = await api(`/api/productions/${S.prod.production.id}`); } catch { return; }
  const strip = (o) => JSON.stringify({ ...o, production: { ...o.production, updated_at: null } });
  if (strip(next) === strip(S.prod)) return;      // nothing changed: don't disturb reading/scrolling
  S.prod = next;
  softRender();
}
/* Re-render without interrupting playback, typing or an open sheet */
function softRender() {
  const ae = document.activeElement;
  if (sheetOpen() || (ae && ["TEXTAREA", "INPUT", "SELECT"].includes(ae.tagName))) { S.pendingRender = true; return; }
  const v = $("#monitor-video");
  const keep = v && !v.paused ? { src: v.getAttribute("src"), t: v.currentTime } : null;
  const sy = window.scrollY, fs = $(".filmstrip")?.scrollLeft, mt = $(".mtl")?.scrollLeft;
  render();
  window.scrollTo(0, sy);
  if (fs != null && $(".filmstrip")) $(".filmstrip").scrollLeft = fs;
  if (mt != null && $(".mtl")) $(".mtl").scrollLeft = mt;
  if (keep) { const nv = $("#monitor-video"); if (nv && nv.getAttribute("src") === keep.src) { nv.currentTime = keep.t; nv.play().catch(() => {}); } }
}

/* ------------------------------------------------------------------ HOME */
function homeView() {
  const prods = S.prods || [], b = S.budget || {}, provs = (S.provs?.providers || []).filter((p) => !p.keyless);
  const active = prods.filter((p) => ["planning", "running", "assembling", "needs_input"].includes(p.status));
  const done = prods.filter((p) => p.status === "completed");
  const conf = provs.filter((p) => p.configured).length;
  const spentPct = Math.min(100, ((b.spent_eur || 0) / (b.monthly_eur || 1)) * 100);
  const lib = (S.lib?.items || []).filter(thumbable);
  return {
    title: `DerteVideos`,
    actions: `<span class="pill ${S.health ? "ok" : "err"}" title="Estado del servidor"><span class="d"></span>${S.health ? "Operativo" : "Sin conexión"}</span>`,
    html: `
    <section class="hero">
      <span class="eyebrow">${icon("sparkle", "sm")} AI Cinema Studio</span>
      <h2>Una instrucción.<br><em>Una producción completa.</em></h2>
      <p>Investigación, guion, dirección artística, narración, música, montaje y control de calidad, en la nube.</p>
      <a class="btn primary xl" href="#/create" style="width:100%;max-width:360px">${icon("film")}Nueva producción</a>
    </section>
    ${active.length ? `<section class="section"><div class="section-head"><h2>En curso</h2><a href="#/projects">Ver todo</a></div>${active.slice(0, 4).map(activeCard).join("")}</section>` : ""}
    <section class="section"><div class="section-head"><h2>Últimos documentales</h2>${done.length ? `<a href="#/projects">Ver todo</a>` : ""}</div>
      ${done.length ? `<div class="rail">${done.slice(0, 8).map(posterCard).join("")}</div>`
        : `<div class="empty"><div class="em-ic">${icon("film")}</div><h3>Tu primer documental empieza aquí</h3><p>Describe una historia y DerteVideos se encarga de producirla de principio a fin.</p><a class="btn primary" href="#/create">Crear ahora</a></div>`}
    </section>
    <section class="section quick">
      <a class="tile" href="#/settings"><span class="k">${icon("wallet", "sm")}Presupuesto ${esc(b.month || "")}</span><span class="v">${eur(b.spent_eur)} <small>de ${eur(b.monthly_eur)}</small></span>
        <div class="progress"><i style="width:${spentPct}%"></i></div></a>
      <a class="tile" href="#/settings"><span class="k">${icon("plug", "sm")}Proveedores</span><span class="v">${conf}<small> / ${provs.length} configurados</small></span>
        <span class="dim" style="font-size:12px">Comprobar conexión en Ajustes</span></a>
      <a class="tile" href="#/library"><span class="k">${icon("library", "sm")}Biblioteca</span><span class="v">${S.lib?.stats?.n ?? 0} <small>recursos</small></span>
        <span class="dim" style="font-size:12px">Ahorro ${money(S.lib?.stats?.saved_usd)}</span></a>
      <a class="tile" href="#/intel"><span class="k">${icon("brain", "sm")}Inteligencia</span><span class="v">${prods.filter((p) => p.market_score != null).length} <small>análisis</small></span><span class="dim" style="font-size:12px">Mercado, previsiones y resultados reales</span></a>
    </section>
    ${lib.length ? `<section class="section"><div class="section-head"><h2>Biblioteca</h2><a href="#/library">Abrir</a></div><div class="gallery">${lib.slice(0, 4).map(libTile).join("")}</div></section>` : ""}`,
  };
}
function activeCard(p) {
  const [k, l] = prodStatus(p);
  const total = p.scenes_total || 0, doneN = p.scenes_done || 0;
  const pct = total ? Math.round((doneN / total) * 100) : null;
  return `<a class="active-card" href="#/production/${p.id}">
    ${pct == null ? `<span class="ring indet" data-l=""></span>` : `<span class="ring" style="--p:${pct}" data-l="${pct}%"></span>`}
    <span class="grow"><span class="t" style="display:block">${esc(p.title || p.command)}</span>
      <span class="s" style="display:block">${total ? `${doneN}/${total} escenas` : "Preproducción"} · ${elapsed(p.created_at)} · ${money(p.spent_usd)}</span>
      <span class="pill ${k}"><span class="d"></span>${esc(l)}</span></span>${icon("chev", "chev sm")}</a>`;
}
function posterCard(p) {
  return `<a class="poster" href="#/watch/${p.id}">
    ${p.thumb_asset_id ? `<img loading="lazy" decoding="async" src="/api/assets/${p.thumb_asset_id}/file" alt="">` : `<div class="ph-art">${icon("film", "lg")}</div>`}
    <div class="shade"></div>${p.duration_s ? `<span class="dur">${dur(p.duration_s)}</span>` : ""}
    <div class="meta"><b>${esc(p.title || p.command)}</b><span>${esc((p.resolution || "").toUpperCase())} · ${ago(p.finished_at || p.created_at)}</span></div></a>`;
}

/* ------------------------------------------------------------------ CREATE */
const SUGGEST = ["Crea un documental cinematográfico de 15 minutos sobre la caída del Imperio romano.",
  "Documental de 5 minutos sobre la construcción de las pirámides de Guiza.",
  "Historia de la Ruta de la Seda en 10 minutos, narrada en español de España.",
  "Documental de 3 minutos sobre el origen del universo, tono contemplativo."];
const STYLES = ["Automático", "Cinematográfico realista", "Reconstrucción histórica", "Ilustración histórica", "Animación 3D", "Anime", "Motion graphics", "Documental clásico"];
function createDefaults() {
  const b = S.budget || {};
  return { cmd: S.draft || "", dur: 660, res: "4k", aspect: "16:9", lang: "es-ES", style: "Automático", budget: Math.round(b.default_production_budget_usd || 37), burn: false, fps: 24, crf: 17 };
}
function createView() {
  const O = S.cr || (S.cr = createDefaults());
  const seg = (name, opts, cur) => `<div class="seg" role="radiogroup">${opts.map(([v, l]) => `<button type="button" role="radio" aria-checked="${v === cur}" class="${v === cur ? "on" : ""}" data-set="${name}" data-v="${v}">${l}</button>`).join("")}</div>`;
  const langL = { "es-ES": "Español (España)", "es-419": "Español (Latinoamérica)", "en-US": "Inglés" }[O.lang];
  return {
    title: "Crear",
    html: `<div class="create">
      <div class="create-head"><div class="orb">${icon("sparkle", "lg")}</div><h1>¿Qué vamos a crear hoy?</h1><p>Una instrucción. Una producción completa.</p></div>
      <div class="prompt-box"><div class="in">
        <label class="sr" for="pcmd">Instrucción</label>
        <textarea id="pcmd" maxlength="6000" placeholder="Crea un documental cinematográfico de 15 minutos sobre la caída del Imperio romano.">${esc(O.cmd)}</textarea>
        <div class="prompt-foot"><span>${icon("brain", "sm")} Primero: análisis de mercado y previsión de audiencia</span><span id="ccount">${O.cmd.length}/6000</span></div>
      </div></div>
      <div class="chips suggest">${SUGGEST.map((s) => `<button class="chip" data-sug="${esc(s)}">${esc(s)}</button>`).join("")}</div>
      <div class="opt-group"><div class="lbl">Duración</div>
        <div class="chips">${[[300, "5 min"], [600, "10 min"], [660, "11 min"], [720, "12 min"], [900, "15 min"]].map(([v, l]) => `<button class="chip ${O.dur === v ? "on" : ""}" data-set="dur" data-v="${v}">${l}</button>`).join("")}</div></div>
      <div class="grid g2" style="margin-top:18px">
        <div><div class="opt-group" style="margin:0"><div class="lbl">Resolución</div>${seg("res", [["1080p", "1080p"], ["4k", "4K"]], O.res)}</div></div>
        <div><div class="opt-group" style="margin:0"><div class="lbl">Formato</div>${seg("aspect", [["16:9", "16:9"], ["9:16", "9:16"], ["1:1", "1:1"]], O.aspect)}</div></div>
      </div>
      <div class="list" style="margin-top:18px">
        <button class="list-row" data-sheet="lang"><span class="lic">${icon("mic", "sm")}</span><span class="grow t">Idioma de la narración</span><span class="val">${esc(langL)}</span>${icon("chev", "chev sm")}</button>
        <button class="list-row" data-sheet="style"><span class="lic">${icon("palette", "sm")}</span><span class="grow t">Estilo cinematográfico</span><span class="val">${esc(O.style)}</span>${icon("chev", "chev sm")}</button>
        <button class="list-row" data-sheet="budget"><span class="lic">${icon("wallet", "sm")}</span><span class="grow t">Presupuesto máximo</span><span class="val">${money(O.budget)}</span>${icon("chev", "chev sm")}</button>
        <label class="list-row" style="margin:0;cursor:pointer"><span class="lic">${icon("edit", "sm")}</span><span class="grow t">Subtítulos incrustados</span>
          <span class="toggle"><input type="checkbox" id="cburn" ${O.burn ? "checked" : ""}><span></span></span></label>
        <div class="list-row"><span class="lic">${icon("sparkle", "sm")}</span><span class="grow"><span class="t" style="display:block">Modo autónomo</span>
          <span class="s" style="display:block;white-space:normal">Solo te pediremos aprobar el análisis de mercado y el estilo visual (y, si hiciera falta, credenciales o presupuesto).</span></span><span class="pill ok">Activo</span></div>
      </div>
      <details class="adv"><summary>Opciones avanzadas ${icon("chev", "sm")}</summary><div class="body grid g2">
        <div class="field"><label for="cfps">Fotogramas por segundo</label><select id="cfps">${[24, 25, 30].map((f) => `<option ${O.fps === f ? "selected" : ""}>${f}</option>`).join("")}</select></div>
        <div class="field"><label for="ccrf">Calidad de compresión (CRF, menor = mejor)</label><select id="ccrf">${[[15, "15 · máster"], [17, "17 · muy alta"], [19, "19 · alta"], [22, "22 · ligera"]].map(([v, l]) => `<option value="${v}" ${O.crf === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      </div></details>
      <div class="estimate" id="estbox">${estimateBox(S.crEst)}</div>
      <div class="sticky-cta"><button class="btn primary xl block" id="pgo" ${S.creating ? 'aria-busy="true" disabled' : ""}>${icon("brain")}${S.creating ? "Iniciando…" : "Analizar e iniciar producción"}</button></div>
    </div>`,
  };
}
function estimateBox(est) {
  if (!est) return `<div class="row" style="justify-content:space-between"><span class="muted">Coste estimado</span><span class="dim">Escribe la instrucción para calcularlo</span></div>`;
  if (est.loading) return `<div class="row" style="justify-content:space-between"><span class="muted">Coste estimado</span><span class="sk" style="width:90px;height:22px"></span></div>`;
  const e = est.estimate;
  return `<div class="row" style="justify-content:space-between;align-items:baseline"><span class="muted">Coste estimado</span><span class="total">${money(e.total)}</span></div>
    <div class="lines">${Object.entries(e.lines).filter(([, v]) => v > 0).map(([k, v]) => `<span>${esc({ llm: "IA (Claude)", tts: "Narración", image_gen: "Imágenes", video_gen: "Vídeo IA", vision_embeddings: "Análisis", render: "Render" }[k] || k)} ${money(v)}</span>`).join("")}</div>
    <div class="dim" style="font-size:12px;margin-top:6px">Estimación con precios configurables. Los bocetos de preproducción tienen presupuesto propio.</div>
    ${est.blockers.map((x) => `<div class="notice">${icon("alert", "sm")}<span>${esc(x.message)} <a href="#/settings">Configurar</a></span></div>`).join("")}`;
}
let estTimer = null;
function scheduleEstimate() {
  clearTimeout(estTimer);
  const O = S.cr;
  if (!O || O.cmd.trim().length < 10) { S.crEst = null; const b = $("#estbox"); if (b) b.innerHTML = estimateBox(null); return; }
  estTimer = setTimeout(async () => {
    S.crEst = { loading: true }; let b = $("#estbox"); if (b) b.innerHTML = estimateBox(S.crEst);
    try { S.crEst = await api(`/api/productions/estimate?command=${encodeURIComponent(O.cmd)}&duration_s=${O.dur}&resolution=${O.res}`); }
    catch { S.crEst = null; }
    b = $("#estbox"); if (b) b.innerHTML = estimateBox(S.crEst);
  }, 600);
}
function bindCreate() {
  const O = S.cr, ta = $("#pcmd");
  ta.oninput = () => { O.cmd = ta.value; S.draft = ta.value; $("#ccount").textContent = `${ta.value.length}/6000`; scheduleEstimate(); };
  ta.onkeydown = (e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") $("#pgo").click(); };
  document.querySelectorAll("[data-sug]").forEach((b) => (b.onclick = () => { O.cmd = b.dataset.sug; ta.value = O.cmd; ta.dispatchEvent(new Event("input")); }));
  document.querySelectorAll("[data-set]").forEach((b) => (b.onclick = () => { const k = b.dataset.set; O[k] = k === "dur" ? +b.dataset.v : b.dataset.v; render(); scheduleEstimate(); }));
  $("#cburn").onchange = (e) => (O.burn = e.target.checked);
  $("#cfps").onchange = (e) => (O.fps = +e.target.value);
  $("#ccrf").onchange = (e) => (O.crf = +e.target.value);
  document.querySelectorAll("[data-sheet]").forEach((b) => (b.onclick = () => createSheet(b.dataset.sheet)));
  $("#pgo").onclick = async () => {
    if (S.creating) return;
    if (O.cmd.trim().length < 10) { toast("Describe el documental que quieres producir", "err"); ta.focus(); return; }
    S.creating = true; render();
    try {
      const ov = await api("/api/productions", { method: "POST", body: { command: O.cmd, budget_usd: O.budget, mode: "autonomous",
        overrides: { duration_s: O.dur, resolution: O.res, aspect: O.aspect, language: O.lang, style: O.style === "Automático" ? undefined : O.style,
          burn_subtitles: O.burn, fps: O.fps, quality_crf: O.crf } } });
      S.cr = null; S.draft = ""; S.crEst = null; S.creating = false;
      location.hash = `#/production/${ov.production.id}`;
      return;
    } catch (e) { toast(e.message, "err"); }
    S.creating = false; if (S.view === "create") render();
  };
  if (!S.crEst) scheduleEstimate();
}
function createSheet(kind) {
  const O = S.cr;
  if (kind === "lang") {
    openSheet("Idioma de la narración", `<div class="list">${[["es-ES", "Español (España)", "Voz castellana, recomendado"], ["es-419", "Español (Latinoamérica)", ""], ["en-US", "Inglés", ""]]
      .map(([v, l, s]) => `<button class="list-row" data-l="${v}"><span class="grow"><span class="t" style="display:block">${l}</span>${s ? `<span class="s" style="display:block">${s}</span>` : ""}</span>${O.lang === v ? icon("check") : ""}</button>`).join("")}</div>`,
      (sh) => sh.querySelectorAll("[data-l]").forEach((b) => (b.onclick = () => { O.lang = b.dataset.l; closeSheet(); render(); })));
  } else if (kind === "style") {
    openSheet("Estilo cinematográfico", `<p class="muted" style="margin-top:0">Es una preferencia inicial: la Dirección Artística te propondrá 3 estilos visuales concretos para aprobar.</p>
      <div class="chips" style="flex-wrap:wrap">${STYLES.map((s) => `<button class="chip ${O.style === s ? "on" : ""}" data-st="${esc(s)}">${esc(s)}</button>`).join("")}</div>
      <div class="field" style="margin-top:14px"><label for="stx">O descríbelo con tus palabras</label><input type="text" id="stx" maxlength="200" placeholder="p. ej. luz de vela, tonos ocres, épica contenida"></div>
      <button class="btn primary block" id="stok">Aplicar</button>`,
      (sh) => { sh.querySelectorAll("[data-st]").forEach((b) => (b.onclick = () => { O.style = b.dataset.st; closeSheet(); render(); }));
        sh.querySelector("#stok").onclick = () => { const v = sh.querySelector("#stx").value.trim(); if (v) O.style = v; closeSheet(); render(); }; });
  } else if (kind === "budget") {
    openSheet("Presupuesto máximo", `<p class="muted" style="margin-top:0">Ningún trabajo se ejecuta si supera este límite, los límites por proveedor o el mensual.</p>
      <div class="field"><label for="bud">Máximo para esta producción (USD)</label><input type="number" id="bud" min="1" max="5000" step="1" inputmode="decimal" value="${O.budget}"></div>
      <button class="btn primary block" id="budok">Guardar</button>`,
      (sh) => { sh.querySelector("#budok").onclick = () => { const v = +sh.querySelector("#bud").value; if (v > 0) { O.budget = v; closeSheet(); render(); scheduleEstimate(); } }; });
  }
}

/* ------------------------------------------------------------------ PROJECTS */
function projectsView() {
  const f = S.pfilter || "all";
  const all = S.prods || [];
  const match = (p) => f === "all" || (f === "active" && ["planning", "running", "assembling"].includes(p.status)) || (f === "done" && p.status === "completed")
    || (f === "attention" && (["needs_input", "failed"].includes(p.status) || p.art_status === "awaiting" || p.market_status === "awaiting"));
  const list = all.filter(match);
  return {
    title: "Proyectos",
    html: `<div class="search" style="margin-bottom:12px">${icon("search", "sm")}<input type="search" id="pq" placeholder="Buscar producción…" value="${esc(S.pq || "")}" aria-label="Buscar producción"></div>
      <div class="chips" style="margin-bottom:14px">${[["all", "Todas"], ["active", "En curso"], ["attention", "Requieren atención"], ["done", "Terminadas"]]
        .map(([k, l]) => `<button class="chip ${f === k ? "on" : ""}" data-pf="${k}">${l}</button>`).join("")}</div>
      ${list.length ? `<div class="list" id="plist">${list.map((p) => { const [k, l] = prodStatus(p);
        return `<a class="list-row" data-title="${esc((p.title || p.command).toLowerCase())}" href="#/${p.status === "completed" ? "watch" : "production"}/${p.id}">
          <span class="lic" style="width:56px;height:40px;border-radius:10px;overflow:hidden;background:#141418">${p.thumb_asset_id ? `<img loading="lazy" src="/api/assets/${p.thumb_asset_id}/file" alt="" style="width:100%;height:100%;object-fit:cover">` : icon("film", "sm")}</span>
          <span class="grow"><span class="t" style="display:block">${esc(p.title || p.command)}</span>
          <span class="s" style="display:block"><span class="pill ${k}" style="min-height:20px;padding:0 8px">${esc(l)}</span> ${p.scenes_total ? `${p.scenes_done}/${p.scenes_total} escenas · ` : ""}${money(p.spent_usd)} · ${ago(p.created_at)}</span></span>${icon("chev", "chev sm")}</a>`; }).join("")}</div>`
        : `<div class="empty"><div class="em-ic">${icon("projects")}</div><h3>${all.length ? "Nada en este filtro" : "Aún no hay producciones"}</h3><p>Las producciones aparecen aquí desde que pulsas «Iniciar producción».</p><a class="btn primary" href="#/create">Nueva producción</a></div>`}
      <section class="section"><div class="section-head"><h2>Editor avanzado</h2><a href="#/editor">Abrir</a></div>
        <div class="muted" style="font-size:14px">Timeline multipista para montar a mano tu propio material. Opcional: la producción autónoma no lo necesita.</div></section>`,
  };
}
function bindProjects() {
  document.querySelectorAll("[data-pf]").forEach((b) => (b.onclick = () => { S.pfilter = b.dataset.pf; render(); }));
  const q = $("#pq");
  const apply = () => { const t = (q.value || "").toLowerCase(); document.querySelectorAll("#plist .list-row").forEach((r) => (r.style.display = r.dataset.title.includes(t) ? "" : "none")); };
  if (q) { q.oninput = () => { S.pq = q.value; apply(); }; apply(); }
}

/* ------------------------------------------------------------------ PRODUCTION: art direction + live studio */
const AGENTS = [["intelligence", "Derte Intelligence", "brain"], ["art_director", "Dirección artística", "palette"], ["director", "Dirección", "target"], ["researcher", "Investigación", "book"], ["scriptwriter", "Guion", "pen"],
  ["cinematographer", "Dirección cinematográfica", "camera"], ["assets", "Recursos audiovisuales", "image"], ["generator", "Generación visual", "sparkle"],
  ["animator", "Animación", "layers"], ["narrator", "Narración", "mic"], ["sound", "Música", "music"], ["editor", "Edición", "scissors"],
  ["retention", "Retención", "brain"], ["qc", "Control de calidad", "shield"]];
function agentState(key, o) {
  const viaAssets = ["generator", "animator"].includes(key);
  const src = o.agents.find((x) => x.agent === (viaAssets ? "assets" : key));
  const cost = (o.costs.by_agent || {})[key] || 0;
  if (!src) return { st: "pending", sub: "Pendiente", cost };
  if (src.blocked) return { st: "blocked", sub: "Bloqueado", cost };
  if (src.failed) return { st: "error", sub: "Error", cost };
  if (src.running) return { st: "working", sub: viaAssets ? "Dentro de Recursos" : (src.stage || "Trabajando"), cost };
  if (src.done && src.done === src.total) return { st: "done", sub: viaAssets && !cost && key === "generator" ? "Sin uso" : "Completado", cost };
  if (src.done) return { st: "working", sub: `${src.done}/${src.total} tareas`, cost };
  return { st: "pending", sub: "Pendiente", cost };
}
const STAGE_L = { planned: "Planificada", assets_ready: "Recursos listos", generating: "Generando recursos", rendering: "Renderizando", done: "Completada", error: "Error" };
const STAGE_C = { done: "s-done", error: "s-err", generating: "s-run", rendering: "s-run" };
const mediaUrl = (id, key) => `/api/productions/${id}/media/${String(key).replace(`productions/${id}/`, "")}`;

function productionView() {
  const o = S.prod;
  const title = esc(o.spec?.director?.title || "Nueva producción");
  const art = o.art || {}, mk = o.market || {};
  if (["running", "queued", "awaiting"].includes(mk.status) && o.production.status !== "cancelled")
    return { title: esc(mk.report?.topic || "Análisis de mercado"), back: "#/projects", wide: true, html: marketView(o) };
  if (!mk.status && !o.scenes.length && o.tasks.some((t) => t.key === "market_intelligence" && t.status !== "done") && o.production.status !== "cancelled")
    return { title: "Análisis de mercado", back: "#/projects", wide: true, html: marketView(o) };
  if (["generating", "queued", "awaiting"].includes(art.status) && o.production.status !== "cancelled") return { title, back: "#/projects", wide: true, html: artView(o) };
  return { title, back: "#/projects", wide: true, actions: `<span id="livedot" class="live-dot ${S.live?.connected ? "on" : ""}"><i></i>En directo</span>`, html: studioView(o) };
}

/* ---- Art direction ---- */
function artView(o) {
  const art = o.art, an = art.analysis || {};
  const waiting = art.status !== "awaiting";
  const pick = S.artPick, combine = S.artCombine || [];
  const textDone = o.tasks.filter((t) => ["research", "script", "retention"].includes(t.key) && t.status === "done").length;
  const props = art.proposals || [];
  return `
  ${o.blockers.length ? blockerCard(o) : ""}
  <div class="row" style="justify-content:space-between;margin-bottom:6px">
    <div><div style="color:var(--lilac);font-size:12.5px;font-weight:650;letter-spacing:.06em;text-transform:uppercase">Dirección artística · ronda ${art.round || 1}</div>
      <h2 style="font-size:24px;font-weight:750;margin-top:4px">${waiting ? "Diseñando tres propuestas visuales…" : "Elige el estilo de tu documental"}</h2></div>
    ${o.art_history ? `<span class="pill">${o.art_history} ronda(s) anterior(es)</span>` : ""}
  </div>
  <p class="muted" style="margin-top:4px">${waiting ? "Bocetos estáticos de referencia. No se genera vídeo ni recursos definitivos hasta que apruebes un estilo." : "Es la única aprobación creativa obligatoria; después la producción continúa sola."}
    ${textDone ? ` Mientras tanto, investigación y guion avanzan (${textDone}/3).` : ""}</p>
  ${an.tematica ? `<div class="chips" style="margin:12px 0 4px">${[an.tematica, an.publico, an.duracion, an.plataforma, ...(an.emociones || [])].filter(Boolean).map((t) => `<span class="chip" style="cursor:default">${esc(t)}</span>`).join("")}</div>` : ""}
  <div class="ad-grid" style="margin-top:14px">${props.map((pr, i) => proposalCard(pr, i, pick, combine, waiting)).join("") ||
    [0, 1, 2].map(() => `<div class="proposal"><div class="shots"><div class="sk" style="border-radius:0"></div><div class="sk" style="border-radius:0"></div><div class="sk" style="border-radius:0"></div></div><div class="pb"><div class="sk" style="height:20px;width:60%"></div><div class="sk" style="height:60px"></div></div></div>`).join("")}</div>
  ${waiting ? `<div class="notice info" style="margin-top:14px">${icon("clock", "sm")}<span>${esc(o.tasks.find((t) => t.key === "art_direction")?.stage || "Preparando la dirección artística")}… Puedes cerrar la app: te avisaremos cuando estén listos.</span></div>` : `
  <div class="feedback glass">
    <label for="artfb" class="sr">Comentarios para la dirección artística</label>
    <textarea id="artfb" rows="2" maxlength="3000" placeholder="«Quiero el estilo 2, pero con una iluminación más oscura»">${esc(S.artFb || "")}</textarea>
    ${S.artRef ? `<div class="notice ok" style="margin-top:8px">${icon("image", "sm")}<span>Referencia adjunta</span><button class="btn sm ghost" id="artrefx" style="margin-left:auto">Quitar</button></div>` : ""}
    <div class="row" style="margin-top:10px;gap:8px">
      <label class="btn sm" style="margin:0">${icon("upload", "sm")}Referencia<input type="file" id="artref" accept="image/*" hidden></label>
      <button class="btn sm" id="artrev" ${S.artBusy ? "disabled" : ""}>${icon("refresh", "sm")}${combine.length > 1 ? "Combinar seleccionadas" : "Nuevos bocetos"}</button>
      <button class="btn sm ghost danger" id="artrej" ${S.artBusy ? "disabled" : ""}>Rechazar todas</button>
      <span class="spacer"></span>
      <button class="btn ai" id="artok" ${!pick || S.artBusy ? "disabled" : ""}>${icon("check", "sm")}Aprobar ${pick ? "estilo " + (props.findIndex((x) => x.id === pick) + 1) : "estilo"}</button>
    </div></div>`}`;
}
function proposalCard(pr, i, pick, combine, waiting) {
  const imgs = pr.images || [];
  const cell = (k) => { const im = imgs[k];
    if (im && im.library_id) return `<div><img loading="lazy" src="/api/library/${im.library_id}/thumb" alt="${esc(im.label)}" data-zoom="${im.library_id}" style="cursor:zoom-in"></div>`;
    const sk = (pr.sketches || [])[k];
    return `<div>${waiting && sk ? `<span class="sk" style="position:absolute;inset:0;border-radius:0"></span>` : ""}<div class="wait">${esc(sk?.label || "")}</div></div>`; };
  return `<article class="proposal ${pick === pr.id ? "picked" : ""}">
    <div class="shots">${cell(0)}${cell(1)}${cell(2)}</div>
    <div class="pb">
      <span class="num">Propuesta ${i + 1} · ${esc((pr.style || "").replace(/_/g, " "))}</span>
      <h3>${esc(pr.name)}</h3>
      <div class="palette">${(pr.palette || []).slice(0, 5).map((c) => `<i style="background:${/^#[0-9a-f]{3,8}$/i.test(c) ? c : "#333"}" title="${esc(c)}"></i>`).join("")}</div>
      <div class="desc2">${esc(pr.logline)}</div>
      <details><summary class="muted" style="cursor:pointer;font-size:13.5px;min-height:32px;display:flex;align-items:center">Detalles de dirección</summary>
        <div class="kv" style="margin-top:8px;font-size:13px">${[["Iluminación", pr.lighting], ["Personajes", pr.characters], ["Escenarios", pr.settings], ["Texturas", pr.textures], ["Cámara", pr.camera], ["Animación", pr.animation], ["Color", pr.color_treatment], ["Composición", pr.composition], ["Por qué", pr.why]]
          .map(([k, v]) => `<span>${k}</span><b style="text-align:left;font-weight:500">${esc(v)}</b>`).join("")}</div></details>
      ${waiting ? "" : `<div class="row" style="margin-top:auto;padding-top:8px;gap:8px">
        <button class="btn sm ${pick === pr.id ? "ai" : ""}" data-pick="${pr.id}" style="flex:1">${pick === pr.id ? icon("check", "sm") + "Elegida" : "Elegir"}</button>
        <label class="btn sm ghost" style="margin:0" title="Seleccionar para combinar"><input type="checkbox" data-comb="${pr.id}" ${combine.includes(pr.id) ? "checked" : ""} style="width:18px;height:18px"> Combinar</label></div>`}
    </div></article>`;
}
function bindArt() {
  const id = S.prod.production.id;
  document.querySelectorAll("[data-pick]").forEach((b) => (b.onclick = () => { S.artPick = b.dataset.pick; render(); }));
  document.querySelectorAll("[data-comb]").forEach((c) => (c.onchange = () => { const s = new Set(S.artCombine || []); c.checked ? s.add(c.dataset.comb) : s.delete(c.dataset.comb); S.artCombine = [...s]; render(); }));
  document.querySelectorAll("[data-zoom]").forEach((im) => (im.onclick = () => openSheet("Boceto", `<img src="/api/library/${im.dataset.zoom}/file" alt="" style="width:100%;border-radius:14px">`)));
  const fb = $("#artfb"); if (fb) fb.oninput = () => (S.artFb = fb.value);
  const ref = $("#artref");
  if (ref) ref.onchange = async () => {
    const f = ref.files[0]; if (!f) return;
    const r = await fetch(`/api/productions/${id}/art/reference?filename=${encodeURIComponent(f.name)}`, { method: "PUT", headers: { "X-DV-CSRF": "1" }, body: f });
    const d = await r.json().catch(() => ({}));
    if (r.ok) { S.artRef = d.library_id; toast("Referencia adjunta", "ok"); render(); } else toast(d.error || "No se pudo subir", "err");
  };
  const rx = $("#artrefx"); if (rx) rx.onclick = () => { S.artRef = null; render(); };
  const act = async (action, body) => {
    S.artBusy = true; render();
    try { S.prod = await api(`/api/productions/${id}/art/${action}`, { method: "POST", body }); S.artFb = ""; S.artRef = null; S.artCombine = []; S.artPick = null;
      toast(action === "approve" ? "Estilo aprobado · la producción continúa" : "Nueva ronda de bocetos en marcha", "ok"); }
    catch (e) { toast(e.message, "err"); }
    S.artBusy = false; render();
  };
  const ok = $("#artok"); if (ok) ok.onclick = () => act("approve", { proposal_id: S.artPick, notes: S.artFb || "" });
  const rev = $("#artrev"); if (rev) rev.onclick = () => act("revise", { feedback: S.artFb || "", combine: S.artCombine || [], reference: S.artRef });
  const rej = $("#artrej"); if (rej) rej.onclick = () => { if (confirm("¿Rechazar las tres propuestas y generar otras nuevas?")) act("reject", { feedback: S.artFb || "" }); };
}

/* ---- Live Production Studio ---- */
function studioView(o) {
  const p = o.production, [sk, sl] = prodStatus({ ...p, art: o.art });
  const scenes = o.scenes;
  const doneN = scenes.filter((s) => s.stage === "done").length;
  let sel = scenes.find((s) => s.scene === S.sel);
  if (!sel) sel = scenes.find((s) => ["generating", "rendering"].includes(s.stage)) || scenes.find((s) => s.preview) || scenes[0];
  if (sel) S.sel = sel.scene;
  const running = o.tasks.filter((t) => t.status === "running");
  const phase = running.length ? running.map(taskLabel).slice(0, 3).join(" · ") : (["completed", "failed", "cancelled", "needs_input"].includes(p.status) ? sl : "En cola");
  return `
  ${o.blockers.length && p.status !== "completed" ? blockerCard(o) : ""}
  ${p.status === "completed" ? `<a class="notice ok" href="#/watch/${p.id}" style="margin:0 0 12px;text-decoration:none">${icon("check", "sm")}<span>Documental terminado. <b>Ver y descargar →</b></span></a>` : ""}
  <div class="studio">
    <div style="min-width:0">
      ${monitorView(o, sel)}
      <div class="filmstrip" role="listbox" aria-label="Escenas">${scenes.map((s) => frameCell(s, s.scene === S.sel)).join("") ||
        `<div class="dim" style="padding:20px 4px">Las escenas aparecerán aquí cuando el storyboard esté planificado.</div>`}</div>
      ${scenes.length ? multitrack(o) : ""}
    </div>
    <aside class="ctx grid" style="gap:14px;align-content:start;min-width:0">
      <div class="surface">
        <div class="row" style="justify-content:space-between"><span class="pill ${sk}"><span class="d"></span>${esc(sl)}</span><span class="dim" style="font-size:12.5px">${elapsed(p.created_at, p.finished_at)}</span></div>
        <div class="progress ${scenes.length ? "" : "indet"}" style="margin:14px 0 8px"><i style="width:${Math.round(o.progress * 100)}%"></i></div>
        <div class="row" style="justify-content:space-between;font-size:13px"><span class="muted">${scenes.length ? `${Math.round(o.progress * 100)}% · ${doneN}/${scenes.length} escenas` : "Preproducción en curso"}</span>
          <span><b>${money(o.costs.spent_usd)}</b> <span class="dim">/ ${money(p.budget_usd)}</span></span></div>
        <div class="phase"><span class="status-dot ${running.length ? "ok" : ""}"></span><span class="muted" style="flex:1;min-width:0">${esc(phase)}</span></div>
        <div class="row" style="margin-top:12px;gap:8px">
          ${["running", "assembling", "planning"].includes(p.status) ? `<button class="btn sm" data-pact="cancel">Cancelar</button>` : ""}
          ${["needs_input", "failed", "cancelled"].includes(p.status) ? `<button class="btn sm primary" data-pact="resume">${icon("refresh", "sm")}Reanudar</button>` : ""}
          ${o.visual_bible ? `<button class="btn sm ghost" id="bible">${icon("palette", "sm")}Biblia visual</button>` : ""}
          <button class="btn sm ghost" id="costs">${icon("wallet", "sm")}Costes</button>
        </div>
      </div>
      <div><div class="section-head" style="margin-bottom:8px"><h2 style="font-size:17px">Agentes</h2></div>
        <div class="agents">${AGENTS.map(([k, l, ic]) => { const a = agentState(k, o);
          return `<button class="agent ${a.st}" data-agent="${k}"><span class="top"><span class="av">${icon(ic, "sm")}</span><span class="nm">${l}</span></span><span class="st">${esc(a.sub)}</span></button>`; }).join("")}</div></div>
      <div class="surface"><div class="section-head" style="margin-bottom:4px"><h2 style="font-size:17px">Actividad</h2></div>
        <ul class="activity">${(o.events || []).slice(0, 12).map((e) => `<li><span class="status-dot ${/error|fail/.test(e.type) ? "err" : /done|ready|rendered|approved|delivered|found|generated/.test(e.type) ? "ok" : ""}" style="margin-top:6px"></span>
          <span style="min-width:0">${esc(e.message)}</span><span class="when">${ago(e.created_at)}</span></li>`).join("") || `<li class="dim">Sin actividad todavía</li>`}</ul></div>
    </aside>
  </div>`;
}
function taskLabel(t) {
  const m = t.key.match(/^scene:(\d+):(\w+)/);
  const base = { narration: "Narración", visuals: "Recursos", render: "Render" };
  const names = { market_intelligence: "Análisis de mercado", market_approval: "Aprobación comercial", director: "Dirección", research: "Investigación", script: "Guion", retention: "Retención", art_direction: "Dirección artística", art_approval: "Aprobación de estilo",
    visual_bible: "Biblia visual", storyboard: "Storyboard", qc_review: "Revisión editorial", music: "Música", assemble: "Montaje final", delivery: "Entrega" };
  return (m ? `${base[m[2]]} esc. ${m[1]}` : names[t.key] || t.key) + (t.stage ? ` — ${t.stage}` : "");
}
function blockerCard(o) {
  const p = o.production;
  return `<div class="notice ${p.status === "failed" ? "err" : ""}" style="margin:0 0 12px;flex-direction:column;align-items:stretch">
    ${o.blockers.map((b) => `<span>${esc(b.message)}</span>`).join("")}
    <div class="row" style="margin-top:8px;gap:8px">
      ${o.blockers.some((b) => b.kind === "credentials") ? `<a class="btn sm" href="#/settings">Configurar proveedores</a>` : ""}
      ${o.blockers.some((b) => b.kind === "budget") ? `<input type="number" id="newbud" min="1" step="1" inputmode="decimal" style="width:110px" value="${Math.ceil(Math.max(p.budget_usd * 1.5, (o.estimate?.total || 0) * 1.2))}"><button class="btn sm" id="setbud">Autorizar presupuesto</button>` : ""}
      <button class="btn sm primary" data-pact="resume">Reanudar</button></div></div>`;
}
function monitorView(o, s) {
  const id = o.production.id;
  if (!s) return `<div class="monitor"><div class="state"><div>${icon("film", "lg")}<div style="margin-top:8px">El monitor mostrará cada escena en cuanto esté disponible.</div></div></div></div>`;
  const pv = s.preview;
  let inner;
  if (S.frameT != null && pv) inner = `<img src="/api/productions/${id}/scenes/${s.scene}/frame?t=${S.frameT.toFixed(3)}&h=${window.innerWidth >= 900 ? 720 : 480}" alt="Fotograma ${S.frameT.toFixed(2)} s">`;
  else if (pv) inner = `<video id="monitor-video" src="${mediaUrl(id, pv.dir + "/" + pv.preview)}" poster="${mediaUrl(id, pv.dir + "/" + pv.thumb)}" playsinline controls preload="metadata"></video>`;
  else if (s.thumbs.length) inner = `<img src="${mediaUrl(id, s.thumbs[0])}" alt=""><div class="state" style="background:linear-gradient(transparent 55%,rgba(0,0,0,.75));place-items:end center"><span>${esc(STAGE_L[s.stage])} · aún sin segmento reproducible</span></div>`;
  else inner = `<div class="state"><div>${["generating", "rendering"].includes(s.stage) ? `<span class="ring indet" data-l="" style="margin:0 auto 10px;display:grid"></span>` : icon("clock", "lg")}<div style="margin-top:8px">${esc(STAGE_L[s.stage] || "Pendiente")}${s.agent ? ` · ${esc(s.agent)}` : ""}</div>${s.stage_text ? `<div class="dim" style="font-size:12.5px;margin-top:4px">${esc(s.stage_text)}</div>` : ""}</div></div>`;
  return `<div class="monitor">${inner}<div class="hud"><span class="pill">Escena ${s.scene}</span><span class="pill">${esc(STAGE_L[s.stage])}</span>${s.duration_source === "estimate" ? `<span class="pill">≈ duración estimada</span>` : ""}</div></div>
    <div class="transport">
      <button class="icon-btn" data-nav="-1" aria-label="Escena anterior">${icon("prev", "sm")}</button>
      ${pv ? `<button class="icon-btn" data-fstep="-1" aria-label="Fotograma anterior">${icon("stepb", "sm")}</button><button class="icon-btn" data-fstep="1" aria-label="Fotograma siguiente">${icon("stepf", "sm")}</button>` : ""}
      <button class="icon-btn" data-nav="1" aria-label="Escena siguiente">${icon("next", "sm")}</button>
      ${pv && S.frameT != null ? `<button class="btn sm ghost" id="backplay">${icon("play", "sm")}Reproducir</button>` : ""}
      <button class="btn sm" id="scenebtn">${icon("edit", "sm")}Escena ${s.scene}</button>
      <span class="tc">${S.frameT != null ? `${S.frameT.toFixed(2)} s / ` : ""}${dur(s.duration)}</span>
    </div>
    ${pv ? `<input class="scrub" type="range" id="scrub" min="0" max="${Math.max(0, s.duration - 0.05).toFixed(2)}" step="0.04" value="${S.frameT ?? 0}" aria-label="Desplazamiento por la escena">` : ""}`;
}
function frameCell(s, sel) {
  const id = S.prod.production.id;
  const th = s.preview ? `${s.preview.dir}/${s.preview.thumb}` : s.thumbs[0] || null;
  return `<button class="frame ${sel ? "sel" : ""} ${STAGE_C[s.stage] || ""}" data-scene="${s.scene}" role="option" aria-selected="${sel}" title="${esc(s.seq_title)}">
    ${th ? `<img loading="lazy" src="${mediaUrl(id, th)}" alt="">` : `<span class="ph">${esc(STAGE_L[s.stage])}</span>`}
    <span class="n">${String(s.scene).padStart(2, "0")}</span><span class="stt"><i></i>${esc(STAGE_L[s.stage])}${s.stage !== "done" && s.progress ? ` · ${Math.round(s.progress * 100)}%` : ""}</span></button>`;
}
const MOTION = ["map", "timeline", "title", "quote", "text_reveal"];
function multitrack(o) {
  const scenes = o.scenes, total = scenes.reduce((a, s) => a + s.duration, 0) || 1;
  const pps = Math.max(8, Math.min(40, 1100 / total));
  let x = 0;
  const pos = scenes.map((s) => { const r = { s, x, w: Math.max(22, s.duration * pps) }; x += r.w; return r; });
  const W = x + 10;
  const st = (v) => (v === "done" ? "" : v === "running" ? "run" : "pending");
  const blk = (r, cls, label, state) => `<span class="blk ${cls} ${state} ${r.s.scene === S.sel ? "sel" : ""}" data-scene="${r.s.scene}" style="left:${r.x}px;width:${r.w - 2}px" title="Escena ${r.s.scene}">${esc(label)}</span>`;
  const lane = (name, inner) => `<div class="lane"><span class="nm">${name}</span><span class="trk" style="width:${W}px">${inner}</span></div>`;
  const mus = o.music || {};
  const musBlocks = (mus.tracks || []).filter((t) => !t.silence).map((t) => { const rs = pos.filter((r) => (t.scenes || []).includes(r.s.scene)); if (!rs.length) return "";
    const a = rs[0].x, b = rs[rs.length - 1].x + rs[rs.length - 1].w; return `<span class="blk m" style="left:${a}px;width:${b - a - 2}px">${esc(t.mood)}${t.procedural ? " · pad básico" : ""}</span>`; }).join("");
  return `<div class="mtl" aria-label="Timeline multipista">
    ${lane("Vídeo", pos.map((r) => blk(r, "v", `${r.s.shots.filter((x) => !MOTION.includes(x.visual_type)).length} planos`, st(r.s.status.visuals))).join(""))}
    ${lane("Animación", pos.filter((r) => r.s.shots.some((x) => MOTION.includes(x.visual_type))).map((r) => blk(r, "a", r.s.shots.filter((x) => MOTION.includes(x.visual_type)).map((x) => x.visual_type).join(", "), st(r.s.status.visuals))).join(""))}
    ${lane("Narración", pos.map((r) => blk(r, "n", r.s.narration_ready ? "voz" : "—", st(r.s.status.narration))).join(""))}
    ${lane("Música", musBlocks || pos.map((r) => blk(r, "m", r.s.music?.mood || "", "pending")).join(""))}
    ${lane("Efectos", pos.filter((r) => (r.s.sfx || []).length).map((r) => blk(r, "f", r.s.sfx.join(", "), "pending")).join(""))}
    ${lane("Subtítulos", pos.map((r) => blk(r, "s", ({ provider: "sincronía exacta", whisper: "alineado", aligner: "alineado", estimate: "estimado" })[r.s.timing] || r.s.timing || "—", r.s.narration_ready ? "" : "pending")).join(""))}
    ${lane("Transiciones", pos.slice(0, -1).map((r) => `<span class="blk t" style="left:${r.x + r.w - 14}px;width:26px" title="${esc(r.s.transition_out)}">${esc((r.s.transition_out || "").slice(0, 3))}</span>`).join(""))}
    <div class="legend"><span><i style="background:rgba(100,168,255,.5)"></i>Completado</span><span><i style="border:1px solid var(--lilac)"></i>En curso</span><span><i style="background:repeating-linear-gradient(45deg,#444 0 3px,transparent 3px 6px)"></i>Pendiente</span>
      <span>Duraciones: render real, narración real o estimación (≈)</span></div>
  </div>`;
}
function bindStudio() {
  const o = S.prod, id = o.production.id;
  document.querySelectorAll("[data-scene]").forEach((b) => (b.onclick = () => { S.sel = +b.dataset.scene; S.frameT = null; render(); }));
  document.querySelectorAll("[data-nav]").forEach((b) => (b.onclick = () => stepScene(+b.dataset.nav)));
  document.querySelectorAll("[data-fstep]").forEach((b) => (b.onclick = () => stepFrame(+b.dataset.fstep)));
  const bp = $("#backplay"); if (bp) bp.onclick = () => { S.frameT = null; render(); };
  const sc = $("#scrub");
  if (sc) { let t = null; sc.oninput = () => { clearTimeout(t); t = setTimeout(() => { S.frameT = +sc.value; render(); }, 140); }; }
  const sb = $("#scenebtn"); if (sb) sb.onclick = () => sceneSheet(S.sel);
  document.querySelectorAll("[data-agent]").forEach((b) => (b.onclick = () => agentSheet(b.dataset.agent)));
  document.querySelectorAll("[data-pact]").forEach((b) => (b.onclick = async () => {
    if (b.dataset.pact === "cancel" && !confirm("¿Cancelar la producción? Lo ya generado se conserva.")) return;
    b.disabled = true;
    try { S.prod = await api(`/api/productions/${id}/${b.dataset.pact}`, { method: "POST" }); } catch (e) { toast(e.message, "err"); }
    render();
  }));
  const setb = $("#setbud"); if (setb) setb.onclick = async () => { try { await api(`/api/productions/${id}/budget`, { method: "POST", body: { budget_usd: +$("#newbud").value } }); toast("Presupuesto autorizado", "ok"); await liveRefresh(); } catch (e) { toast(e.message, "err"); } };
  const bib = $("#bible"); if (bib) bib.onclick = bibleSheet;
  const cs = $("#costs"); if (cs) cs.onclick = costsSheet;
}
function stepScene(d) {
  const sc = S.prod.scenes; if (!sc.length) return;
  const i = Math.max(0, Math.min(sc.length - 1, sc.findIndex((s) => s.scene === S.sel) + d));
  S.sel = sc[i].scene; S.frameT = null; render();
}
function stepFrame(d) {
  const s = S.prod.scenes.find((x) => x.scene === S.sel); if (!s?.preview) return;
  const fps = S.prod.spec?.settings?.fps || 24;
  const v = $("#monitor-video");
  const base = S.frameT != null ? S.frameT : v ? v.currentTime : 0;
  if (v) v.pause();
  S.frameT = Math.max(0, Math.min(s.duration - 0.05, base + d / fps));
  render();
}
function agentSheet(key) {
  const o = S.prod, label = (AGENTS.find((a) => a[0] === key) || [])[1] || key;
  const tasks = o.tasks.filter((t) => t.agent === key || (["generator", "animator"].includes(key) && t.agent === "assets"));
  const a = agentState(key, o);
  openSheet(label, `<div class="row" style="justify-content:space-between;margin-bottom:12px"><span class="pill ${a.st === "done" ? "ok" : a.st === "error" ? "err" : a.st === "blocked" ? "warn" : a.st === "working" ? "ai-c" : ""}">${esc(a.sub)}</span><b>${money(a.cost)}</b></div>
    ${["generator", "animator"].includes(key) ? `<p class="muted" style="margin-top:0;font-size:13.5px">Este agente trabaja dentro de las tareas de Recursos de cada escena; su coste propio aparece arriba.</p>` : ""}
    ${tasks.length ? `<div class="list">${tasks.map((t) => `<div class="list-row"><span class="status-dot ${t.status === "done" ? "ok" : t.status === "failed" ? "err" : t.status === "blocked" ? "warn" : ""}"></span>
      <span class="grow"><span class="t" style="display:block">${esc(taskLabel(t))}</span><span class="s" style="display:block;white-space:normal">${esc(t.error || { done: "Completado", running: "Trabajando", pending: "Pendiente", queued: "En cola", failed: "Error", blocked: "Bloqueado", cancelled: "Cancelado", skipped: "Omitido" }[t.status] || t.status)}${t.attempts > 1 ? ` · ${t.attempts} intentos` : ""}</span></span>
      <span class="val">${t.cost_usd ? money(t.cost_usd) : ""}</span></div>`).join("")}</div>` : `<div class="empty">Sin tareas todavía</div>`}`);
}
function bibleSheet() {
  const b = S.prod.visual_bible;
  openSheet("Biblia visual", `<h3 style="font-size:20px">${esc(b.style_name)}</h3><p class="muted">${esc(b.summary)}</p>
    <div class="palette" style="margin:10px 0">${(b.palette || []).map((c) => `<i style="background:${/^#[0-9a-f]{3,8}$/i.test(c.hex) ? c.hex : "#333"};width:34px;height:34px" title="${esc(c.name)}"></i>`).join("")}</div>
    ${(b.reference_images || []).length ? `<div class="gallery" style="margin:12px 0">${b.reference_images.map((l) => `<div class="gitem"><img class="ld" loading="lazy" src="/api/library/${l}/thumb" alt=""></div>`).join("")}</div>` : ""}
    <div class="kv" style="font-size:13.5px">${[["Iluminación", b.lighting], ["Arquitectura", b.architecture], ["Vestuario", b.costume], ["Texturas", b.textures], ["Color", b.color_treatment], ["Proporciones", b.proportions], ["Animación", b.animation_type], ["Cámara", (b.camera_moves || []).join(", ")]]
      .map(([k, v]) => `<span>${k}</span><b style="text-align:left;font-weight:500">${esc(v)}</b>`).join("")}</div>
    ${(b.characters || []).length ? `<h3 style="font-size:15px;margin:16px 0 8px">Personajes</h3><div class="list">${b.characters.map((c) => `<div class="list-row"><span class="grow"><span class="t" style="display:block">${esc(c.name)}</span><span class="s" style="display:block;white-space:normal">${esc(c.look)} · ${esc(c.costume)}</span></span></div>`).join("")}</div>` : ""}
    <h3 style="font-size:15px;margin:16px 0 8px">Restricciones</h3><ul class="muted" style="padding-left:18px;margin:0">${(b.constraints || []).map((c) => `<li>${esc(c)}</li>`).join("")}</ul>`);
}
function costsSheet() {
  const c = S.prod.costs;
  const tbl = (obj) => Object.entries(obj || {}).sort((a, b) => b[1] - a[1]).map(([k, v]) => `<div class="list-row" style="min-height:44px"><span class="grow t">${esc(k)}</span><span class="val">${money(v)}</span></div>`).join("") || `<div class="list-row dim">Sin costes</div>`;
  openSheet("Costes de la producción", `<div class="kv" style="margin-bottom:14px"><span>Acumulado</span><b>${money(c.spent_usd)}</b><span>Presupuesto</span><b>${money(S.prod.production.budget_usd)}</b>
    <span>Tokens</span><b>${(c.tokens_in + c.tokens_out).toLocaleString("es-ES")}</b><span>Ahorro por reutilización</span><b>${money(c.savings_usd)}</b></div>
    <h3 style="font-size:15px;margin:0 0 8px">Por agente</h3><div class="list">${tbl(c.by_agent)}</div>
    <h3 style="font-size:15px;margin:16px 0 8px">Por proveedor</h3><div class="list">${tbl(c.by_provider)}</div>
    <h3 style="font-size:15px;margin:16px 0 8px">Por escena</h3><div class="list">${tbl(Object.fromEntries(Object.entries(c.by_scene || {}).map(([k, v]) => ["Escena " + k, v])))}</div>`);
}
function sceneSheet(n) {
  const o = S.prod, s = o.scenes.find((x) => x.scene === n); if (!s) return;
  const id = o.production.id;
  const canEdit = o.production.status !== "cancelled";
  openSheet(`Escena ${n} · ${s.seq_title}`, `
    <div class="row" style="gap:6px;margin-bottom:10px"><span class="pill ${s.stage === "done" ? "ok" : s.stage === "error" ? "err" : "ai-c"}">${esc(STAGE_L[s.stage])}</span><span class="pill">${dur(s.duration)}${s.duration_source === "estimate" ? " ≈" : ""}</span>
      <span class="pill">${money(s.cost_usd)}</span>${s.versions ? `<span class="pill">${s.versions} versión(es) anterior(es)</span>` : ""}</div>
    <p style="font-family:Georgia,serif;font-size:15.5px;line-height:1.55;margin:0 0 12px">${esc(s.narration)}</p>
    <div class="list" style="margin-bottom:14px">${s.shots.map((x, k) => `<div class="list-row"><span class="lic">${k + 1}</span><span class="grow"><span class="t" style="display:block">${esc(x.visual_type.replace(/_/g, " "))}</span>
      <span class="s" style="display:block;white-space:normal">${esc(x.description)}${s.resolved[k] ? ` · ${esc(s.resolved[k].note || s.resolved[k].provider || "")}` : ""}</span></span></div>`).join("")}</div>
    ${canEdit ? `<label for="modtx">Pide un cambio para esta escena</label>
    <textarea id="modtx" rows="2" maxlength="1500" placeholder="«Haz que esta escena sea más épica»"></textarea>
    <div class="chips" style="margin:8px 0 12px">${["Haz que esta escena sea más épica", "Mejora la iluminación del escenario", "Reduce la velocidad del movimiento de cámara", "Cambia la animación por una reconstrucción más realista"].map((q) => `<button class="chip" data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div>
    <div id="modplan"></div>
    <button class="btn ai block" id="modgo">${icon("wand", "sm")}Analizar cambio</button>` : ""}
    <div id="vers" style="margin-top:16px"></div>`,
  (sh) => {
    sh.querySelectorAll("[data-q]").forEach((c) => (c.onclick = () => (sh.querySelector("#modtx").value = c.dataset.q)));
    const go = sh.querySelector("#modgo");
    if (go) go.onclick = async () => {
      const box = sh.querySelector("#modplan");
      if (go.dataset.plan) {
        go.disabled = true; go.textContent = "Aplicando…";
        try { const r = await api(`/api/productions/${id}/scenes/${n}/modify`, { method: "POST", body: { plan_id: go.dataset.plan } }); S.prod = r.overview; toast(`Escena ${n}: cambio en marcha`, "ok"); closeSheet(); render(); }
        catch (e) { toast(e.message, "err"); go.disabled = false; }
        return;
      }
      const tx = sh.querySelector("#modtx").value.trim(); if (tx.length < 4) { toast("Describe el cambio", "err"); return; }
      go.disabled = true; go.textContent = "Analizando…";
      try {
        const pl = await api(`/api/productions/${id}/scenes/${n}/modify`, { method: "POST", body: { instruction: tx } });
        box.innerHTML = `<div class="notice info" style="flex-direction:column;align-items:stretch;gap:4px"><b>${esc(pl.understood)}</b>
          <span>Se modificará: ${esc(pl.affected.join(", ") || "—")}</span>
          <span>Coste adicional estimado: <b>${money(pl.estimate_usd)}</b> · ${esc(Object.entries(pl.lines).map(([k, v]) => `${k} ${money(v)}`).join(" · "))}</span>
          <span class="dim" style="color:inherit;opacity:.8">La versión actual se conserva y puedes restaurarla.</span></div>`;
        go.dataset.plan = pl.plan_id; go.disabled = false; go.innerHTML = `${icon("check", "sm")}Confirmar y aplicar`; go.className = "btn primary block";
      } catch (e) { toast(e.message, "err"); go.disabled = false; go.innerHTML = `${icon("wand", "sm")}Analizar cambio`; }
    };
    if (s.versions) api(`/api/productions/${id}/scenes/${n}/versions`).then((vs) => {
      sh.querySelector("#vers").innerHTML = `<h3 style="font-size:15px;margin:0 0 8px">Versiones anteriores</h3><div class="list">${vs.map((v) => `<div class="list-row"><span class="grow"><span class="t" style="display:block">v${v.v} · ${esc(v.reason)}</span><span class="s" style="display:block">${ago(v.at)}</span></span><button class="btn sm" data-restore="${v.v}">Restaurar</button></div>`).join("")}</div>`;
      sh.querySelectorAll("[data-restore]").forEach((b) => (b.onclick = async () => { try { S.prod = await api(`/api/productions/${id}/scenes/${n}/versions`, { method: "POST", body: { version: +b.dataset.restore } }); toast("Versión restaurada", "ok"); closeSheet(); render(); } catch (e) { toast(e.message, "err"); } }));
    }).catch(() => {});
  });
}

/* ------------------------------------------------------------------ WATCH (finished documentary) */
function watchView() {
  const o = S.prod, p = o.production, d = o.delivery, q = o.quality || {}, m = d?.metadata || {};
  if (!d) return { title: "Documental", back: "#/projects", html: `<div class="empty"><div class="em-ic">${icon("clock")}</div><h3>Todavía en producción</h3><p>Sigue el progreso en el Live Production Studio.</p><a class="btn primary" href="#/production/${p.id}">Abrir estudio</a></div>` };
  const f = d.files || {};
  const dlc = (fid, ic, l) => `<a class="dl ${fid ? "" : "off"}" ${fid ? `href="/api/assets/${fid}/file?download=1"` : 'aria-disabled="true"'}>${icon(ic)}${l}</a>`;
  const usedProv = Object.entries(q.providers || {}).map(([k, v]) => `${k} ×${v}`).join(" · ");
  return {
    title: esc(m.title || "Documental"), back: "#/projects",
    html: `<div class="watch-hero"><div class="player"><video controls playsinline preload="metadata" src="/api/assets/${f.video}/file" ${f.jpg ? `poster="/api/assets/${f.jpg}/file"` : ""}>
      ${f.vtt ? `<track kind="subtitles" srclang="es" label="Español" src="/api/assets/${f.vtt}/file" default>` : ""}</video></div></div>
    <div class="watch-body">
      <h1>${esc(m.title)}</h1>
      <div class="watch-meta"><span>${esc(q.output || "")}</span><span class="sep"></span><span>${money(o.costs.spent_usd)}</span><span class="sep"></span><span>${o.scenes.length} escenas</span>
        ${q.final_qc ? `<span class="pill ${q.final_qc.passed ? "ok" : "warn"}">QC ${q.final_qc.score}/100</span>` : ""}${q.final_qc?.lufs != null ? `<span class="pill">${q.final_qc.lufs} LUFS</span>` : ""}</div>
      <div class="notice ${q.native_ratio === 1 ? "ok" : ""}" style="margin:0 0 16px">${icon(q.native_ratio === 1 ? "check" : "alert", "sm")}<span>${esc(q.label || "")}</span></div>
      <div class="dl-grid">${dlc(f.video, "download", "Vídeo MP4")}${dlc(f.srt, "edit", "Subtítulos SRT")}${dlc(f.vtt, "edit", "Subtítulos VTT")}${dlc(f.jpg, "image", "Miniatura YouTube")}${dlc(f.metadata, "book", "Metadatos")}</div>
      <section class="section"><div class="section-head"><h2>Descripción</h2></div><div class="surface"><div class="desc">${esc(m.description || "")}</div></div></section>
      <section class="section"><div class="section-head"><h2>Producción</h2><a href="#/production/${p.id}">Abrir estudio</a></div>
        <div class="list">
          <div class="list-row"><span class="grow"><span class="t" style="display:block">Recursos utilizados · ${q.shots || 0} planos</span>${usedProv ? `<span class="s" style="display:block;white-space:normal">${esc(usedProv)}</span>` : ""}</span></div>
          <div class="list-row"><span class="grow t">Planos a resolución nativa</span><span class="val">${q.native_shots ?? "—"} de ${q.shots ?? "—"}</span></div>
          <div class="list-row"><span class="grow t">Subtítulos</span><span class="val">${esc(Object.entries(q.subtitle_timing || {}).map(([k, v]) => `${({ provider: "sincronía exacta", whisper: "alineados", estimate: "estimados" })[k] || k} ×${v}`).join(" · ") || "—")}</span></div>
          <div class="list-row"><span class="grow t">Coste final</span><span class="val">${money(o.costs.spent_usd)}</span></div>
          <div class="list-row"><span class="grow t">Ahorro por reutilización</span><span class="val">${money(o.costs.savings_usd)}</span></div>
          ${o.visual_bible ? `<button class="list-row" id="bible"><span class="grow t">Biblia visual · ${esc(o.visual_bible.style_name)}</span>${icon("chev", "chev sm")}</button>` : ""}
          ${q.visual_review ? `<div class="list-row"><span class="grow t">Revisión visual IA</span><span class="val">${q.visual_review.quality}/5${q.visual_review.ai_artifacts ? " · posibles artefactos" : ""}</span></div>` : ""}
        </div></section>
      ${performanceBlock(S.perf, o)}
      <section class="section"><div class="section-head"><h2>Publicación</h2></div>
        <div class="list"><div class="list-row"><span class="lic">${icon("yt", "sm")}</span><span class="grow"><span class="t" style="display:block">YouTube</span><span class="s" style="display:block;white-space:normal">La subida automática aún no está implementada: descarga el vídeo, la miniatura y los metadatos, súbelo y vincula el enlace arriba para el seguimiento.</span></span><span class="pill">Próximamente</span></div></div></section>
      ${(q.notes || []).length ? `<details class="adv"><summary>Notas de calidad (${q.notes.length}) ${icon("chev", "sm")}</summary><div class="body"><ul class="muted" style="padding-left:18px;margin:0;font-size:13.5px">${q.notes.map((n) => `<li>${esc(n.message)}</li>`).join("")}</ul></div></details>` : ""}
    </div>`,
  };
}

/* ------------------------------------------------------------------ LIBRARY */
const LKINDS = [["", "Todo"], ["video", "Vídeos"], ["image", "Imágenes"], ["music", "Música"], ["sfx", "Efectos"], ["animation", "Animaciones"], ["model3d", "3D"], ["map", "Mapas"]];
const thumbable = (a) => ["image", "map", "texture", "video", "animation"].includes(a.kind);
function libTile(a) {
  return `<button class="gitem" data-lib="${a.id}" aria-label="${esc(a.description?.split(".")[0] || a.filename)}">
    ${thumbable(a) ? `<img loading="lazy" decoding="async" src="/api/library/${a.id}/thumb" alt="">` : ""}
    <span class="ph">${thumbable(a) ? "" : icon(a.kind === "music" || a.kind === "sfx" ? "music" : "box", "lg")}</span>
    <span class="pill kind">${esc(a.kind)}</span>
    <span class="ov"><span class="t">${esc(a.description?.split(".")[0] || a.filename)}</span>${a.quality_class ? `<span>${esc(a.quality_class.replace("native_", ""))}</span>` : ""}</span></button>`;
}
function libraryView() {
  const L = S.lib || { items: [], stats: {} }, st = L.stats || {};
  const pend = (S.acq || []).filter((a) => a.status === "pending");
  return {
    title: "Biblioteca",
    actions: `<button class="icon-btn" id="libimp" aria-label="Importar recurso">${icon("upload")}</button>`,
    html: `<div class="search" style="margin-bottom:12px">${icon("search", "sm")}<input type="search" id="lq" enterkeyhint="search" placeholder="Busca por significado: «legionarios al amanecer»" value="${esc(S.libQ || "")}" aria-label="Buscar en la biblioteca"></div>
      <div class="chips" style="margin-bottom:12px">${LKINDS.map(([k, l]) => `<button class="chip ${(S.libKind || "") === k ? "on" : ""}" data-lk="${k}">${l}</button>`).join("")}</div>
      <div class="row muted" style="gap:14px;margin-bottom:14px;font-size:13px"><span>${st.n ?? 0} recursos</span><span>${st.uses ?? 0} usos</span><span>Ahorro ${money(st.saved_usd)}</span></div>
      ${pend.length ? `<button class="notice" id="acqbtn" style="width:100%;border:0;text-align:left;margin:0 0 14px;cursor:pointer">${icon("alert", "sm")}<span>${pend.length} recurso(s) pendiente(s) de adquisición manual (p. ej. Envato Elements)</span></button>` : ""}
      ${L.items.length ? `<div class="gallery" id="gal">${L.items.map(libTile).join("")}</div>
        ${L.has_more && !S.libQ ? `<button class="btn block" id="libmore" style="margin-top:14px">Cargar más</button>` : ""}`
        : `<div class="empty"><div class="em-ic">${icon("library")}</div><h3>${S.libQ ? "Sin resultados" : "La biblioteca crece con cada producción"}</h3><p>Cada recurso descargado, generado o importado queda catalogado con su licencia y se reutiliza en futuros documentales.</p></div>`}`,
  };
}
function bindLibrary() {
  document.querySelectorAll(".gitem img").forEach((im) => { if (im.complete) im.classList.add("ld"); else im.addEventListener("load", () => im.classList.add("ld")); });
  const lq = $("#lq");
  if (lq) { let t; lq.oninput = () => { clearTimeout(t); t = setTimeout(async () => { S.libQ = lq.value.trim(); await refresh(); const n = $("#lq"); if (n) { n.focus(); n.setSelectionRange(n.value.length, n.value.length); } }, 450); }; }
  document.querySelectorAll("[data-lk]").forEach((b) => (b.onclick = async () => { S.libKind = b.dataset.lk; await refresh(); }));
  document.querySelectorAll("[data-lib]").forEach((b) => (b.onclick = () => libSheet(S.lib.items.find((x) => x.id === b.dataset.lib))));
  const more = $("#libmore");
  if (more) more.onclick = async () => {
    more.disabled = true; S.libOffset = (S.libOffset || 0) + 48;
    const r = await api(`/api/library?kind=${S.libKind || ""}&limit=48&offset=${S.libOffset}`);
    S.lib.items = S.lib.items.concat(r.items); S.lib.has_more = r.has_more; render();
  };
  const imp = $("#libimp"); if (imp) imp.onclick = () => importSheet();
  const acq = $("#acqbtn"); if (acq) acq.onclick = acqSheet;
}
function libSheet(a) {
  if (!a) return;
  const v = a.vision || {};
  openSheet(a.description?.split(".")[0] || a.filename, `
    ${thumbable(a) ? `<img src="/api/library/${a.id}/thumb" alt="" style="width:100%;border-radius:16px;margin-bottom:12px">` : ""}
    ${a.kind === "video" || a.kind === "animation" ? `<button class="btn block" id="libplay" style="margin-bottom:12px">${icon("play", "sm")}Reproducir original</button>` : ""}
    ${a.kind === "music" || a.kind === "sfx" ? `<audio controls preload="none" src="/api/library/${a.id}/file" style="width:100%;margin-bottom:12px"></audio>` : ""}
    <div class="list">
      ${[["Procedencia", a.provider], ["Licencia", a.license + (a.requires_attribution ? " · requiere atribución" : "")], ["Atribución", a.attribution], ["Resolución", a.width ? `${a.width}×${a.height}` : null],
        ["Calidad", a.quality_class], ["Duración", a.duration_s ? dur(a.duration_s) : null], ["Época", a.era], ["Lugar", a.location], ["Reutilizado", `${a.usage_count} veces`],
        ["Coste de adquisición", money(a.acquisition_cost_usd)], ["Ámbito de licencia", a.project_scope.length ? "Limitado a un proyecto" : "Cualquier proyecto propio"], ["Búsqueda", a.embedding_model ? "Semántica (embeddings)" : "Léxica"]]
        .filter(([, x]) => x != null && x !== "").map(([k, x]) => `<div class="list-row" style="min-height:44px"><span class="grow" style="color:var(--text-2)">${k}</span><span class="val" style="max-width:62%;white-space:normal">${esc(x)}</span></div>`).join("")}
    </div>
    ${a.source_url ? `<a class="btn ghost block" style="margin-top:10px" href="${esc(a.source_url)}" target="_blank" rel="noopener noreferrer">Ver origen</a>` : ""}
    ${v.description ? `<p class="muted" style="font-size:13.5px">${esc(v.description)}</p>` : ""}
    ${a.tags ? `<div class="chips" style="flex-wrap:wrap;margin-top:8px">${a.tags.split(",").slice(0, 14).filter((t) => t.trim()).map((t) => `<span class="chip" style="cursor:default;min-height:28px;font-size:12.5px">${esc(t.trim())}</span>`).join("")}</div>` : ""}`,
  (sh) => { const p = sh.querySelector("#libplay"); if (p) p.onclick = () => { p.outerHTML = `<video controls autoplay playsinline src="/api/library/${a.id}/file" style="width:100%;border-radius:14px;margin-bottom:12px"></video>`; }; });
}
function importSheet(queueId, query) {
  openSheet("Importar recurso con licencia", `<p class="muted" style="margin-top:0;font-size:13.5px">Para Envato Elements: descárgalo con tu suscripción, registra la licencia para el proyecto en Elements e impórtalo aquí con el código.</p>
    <div class="field"><label for="imf">Archivo</label><input type="file" id="imf"></div>
    <div class="grid g2" style="gap:10px">
      <div class="field"><label for="imk">Tipo</label><select id="imk">${["video", "image", "music", "sfx", "map", "texture", "model3d"].map((k) => `<option>${k}</option>`).join("")}</select></div>
      <div class="field"><label for="imp">Proveedor</label><select id="imp"><option value="envato_elements">Envato Elements</option><option value="user_upload">Propio</option><option value="other">Otro</option></select></div>
      <div class="field"><label for="iml">Licencia / código</label><input type="text" id="iml"></div>
      <div class="field"><label for="imj">Proyecto</label><select id="imj"><option value="">Cargando…</option></select></div>
      <div class="field"><label for="imt">Etiquetas</label><input type="text" id="imt" value="${esc(query || "")}"></div>
      <div class="field"><label for="ime">Época</label><input type="text" id="ime"></div>
    </div>
    <div class="progress" id="improg" style="display:none;margin:6px 0 12px"><i style="width:0"></i></div>
    <button class="btn primary block" id="imgo">Importar</button>`,
  async (sh) => {
    const projs = S.projects && S.projects.length ? S.projects : (S.projects = await api("/api/projects").catch(() => []));
    sh.querySelector("#imj").innerHTML = projs.map((p) => `<option value="${p.id}">${esc(p.name.slice(0, 60))}</option>`).join("") || `<option value="">(sin proyectos)</option>`;
    sh.querySelector("#imgo").onclick = () => {
      const f = sh.querySelector("#imf").files[0]; if (!f) { toast("Elige un archivo", "err"); return; }
      const q = new URLSearchParams({ filename: f.name, kind: sh.querySelector("#imk").value, provider: sh.querySelector("#imp").value, license: sh.querySelector("#iml").value || "user_owned",
        license_code: sh.querySelector("#iml").value, project_id: sh.querySelector("#imj").value || "", tags: sh.querySelector("#imt").value, era: sh.querySelector("#ime").value, queue_id: queueId || "" });
      const xhr = new XMLHttpRequest(); xhr.open("PUT", `/api/library/import?${q}`); xhr.setRequestHeader("X-DV-CSRF", "1");
      const pr = sh.querySelector("#improg"); pr.style.display = "block";
      xhr.upload.onprogress = (e) => { if (e.lengthComputable) pr.firstChild.style.width = `${(e.loaded / e.total) * 100}%`; };
      xhr.onload = async () => { if (xhr.status >= 300) toast(JSON.parse(xhr.responseText || "{}").error || "Error", "err"); else { toast("Recurso catalogado", "ok"); closeSheet(); await refresh(); } };
      xhr.send(f);
    };
  });
}
function acqSheet() {
  const pend = (S.acq || []).filter((a) => a.status === "pending");
  openSheet("Pendientes de adquisición", `<div class="list">${pend.map((a) => `<div class="list-row"><span class="grow"><span class="t" style="display:block;white-space:normal">${esc(a.query)}</span><span class="s" style="display:block;white-space:normal">${esc(a.provider)} · ${esc(a.reason)}</span></span>
    <button class="btn sm" data-qimp="${a.id}" data-qq="${esc(a.query)}">Importar</button><button class="icon-btn" data-qdis="${a.id}" aria-label="Descartar">${icon("close", "sm")}</button></div>`).join("")}</div>`,
  (sh) => {
    sh.querySelectorAll("[data-qimp]").forEach((b) => (b.onclick = () => importSheet(b.dataset.qimp, b.dataset.qq)));
    sh.querySelectorAll("[data-qdis]").forEach((b) => (b.onclick = async () => { await api(`/api/acquisitions/${b.dataset.qdis}/dismiss`, { method: "POST" }); S.acq = await api("/api/acquisitions"); acqSheet(); }));
  });
}

/* ------------------------------------------------------------------ SETTINGS */
function settingsView() {
  const B = S.budget || {}, P = S.provs?.providers || [], C = S.pcheck;
  const pct = Math.min(100, (((B.spent_usd || 0) + (B.reserved_usd || 0)) / ((B.monthly_eur || 1) * (B.eur_usd || 1.08))) * 100);
  return {
    title: "Ajustes",
    html: `<section><div class="section-head"><h2>Presupuesto</h2><button class="link" id="budedit">Editar</button></div>
      <div class="surface meter">
        <div class="nums"><span class="big">${eur(B.spent_eur)} <small>de ${eur(B.monthly_eur)} este mes</small></span></div>
        <div class="progress"><i style="width:${pct}%"></i></div>
        <div class="kv"><span>Restante</span><b>${eur(B.remaining_eur)}</b><span>Máximo por producción</span><b>${eur(B.per_production_eur)}</b>
          <span>Preproducción (bocetos)</span><b>${eur(B.preproduction_eur)}</b><span>Producciones este mes</span><b>${B.productions ?? 0}</b>
          <span>Ahorro por reutilización</span><b>${money(B.saved_usd)}</b>${B.reserved_usd ? `<span>Reservado en trabajos activos</span><b>${money(B.reserved_usd)}</b>` : ""}</div>
      </div></section>
    <section class="section"><div class="section-head"><h2>Proveedores</h2><button class="link" id="pchk" ${S.pchecking ? "disabled" : ""}>${S.pchecking ? "Comprobando…" : "Comprobar conexión"}</button></div>
      <div class="list">${P.map((p) => { const c = C?.[p.id]; const ok = c ? c.ok : null;
        return `<button class="list-row" data-prov="${p.id}"><span class="status-dot ${ok === true ? "ok" : ok === false ? "err" : p.configured ? "warn" : ""}"></span>
          <span class="grow"><span class="t" style="display:block">${esc(p.label)}</span><span class="s" style="display:block">${ok === true ? "Operativo" : ok === false ? "Sin conexión" : p.configured ? "Configurado · sin comprobar" : "Sin configurar"} · ${esc(p.unlocks)}</span></span>${icon("chev", "chev sm")}</button>`; }).join("")}</div>
      <div class="dim" style="font-size:12.5px;margin-top:8px">La comprobación usa endpoints gratuitos y no consume créditos. Las claves nunca se muestran.</div></section>
    <section class="section"><div class="section-head"><h2>Cuenta</h2></div>
      <div class="list"><div class="list-row"><span class="lic">${icon("user", "sm")}</span><span class="grow t">${esc(S.user.email)}</span></div>
        <a class="list-row" href="#/intel"><span class="lic">${icon("brain", "sm")}</span><span class="grow"><span class="t" style="display:block">Inteligencia de mercado</span><span class="s" style="display:block">Canal, YouTube Analytics, pesos y RPM</span></span>${icon("chev", "chev sm")}</a>
        <button class="list-row" id="install"><span class="lic">${icon("download", "sm")}</span><span class="grow"><span class="t" style="display:block">Instalar en iPhone o iPad</span><span class="s" style="display:block">Safari → Compartir → Añadir a pantalla de inicio</span></span>${icon("chev", "chev sm")}</button>
        <button class="list-row" id="logout"><span class="lic">${icon("logout", "sm")}</span><span class="grow t" style="color:var(--red)">Cerrar sesión</span></button></div></section>
    <details class="adv"><summary>Ajustes avanzados ${icon("chev", "sm")}</summary><div class="body">
      <div class="list" style="margin-bottom:12px"><a class="list-row" href="#/editor"><span class="grow t">Editor avanzado (timeline manual)</span>${icon("chev", "chev sm")}</a></div>
      <div class="muted" style="font-size:13px;margin-bottom:8px">Tabla de precios (supuestos; editable con DV_PRICE_TABLE_JSON en el servidor)</div>
      <div class="list">${Object.entries(B.prices || {}).map(([k, v]) => `<div class="list-row" style="min-height:40px"><span class="grow mono">${esc(k)}</span><span class="val mono">${v}</span></div>`).join("")}</div>
    </div></details>`,
  };
}
function bindSettings() {
  const ed = $("#budedit"); if (ed) ed.onclick = budgetSheet;
  const ch = $("#pchk");
  if (ch) ch.onclick = async () => { S.pchecking = true; render(); try { S.pcheck = await api("/api/providers/check", { method: "POST" }); } catch (e) { toast(e.message, "err"); } S.pchecking = false; render(); };
  document.querySelectorAll("[data-prov]").forEach((b) => (b.onclick = () => providerSheet(S.provs.providers.find((p) => p.id === b.dataset.prov))));
  const lo = $("#logout"); if (lo) lo.onclick = async () => { await api("/api/auth/logout", { method: "POST" }); S.user = null; liveDisconnect(); location.hash = "#/"; load(); };
  const ins = $("#install"); if (ins) ins.onclick = () => openSheet("Instalar DerteVideos", `<ol class="muted" style="padding-left:20px;line-height:1.9;margin-top:0"><li>Abre <b>videos.derteapp.com</b> en Safari.</li><li>Pulsa el botón <b>Compartir</b>.</li><li>Elige <b>Añadir a pantalla de inicio</b>.</li></ol>
    <p class="dim" style="font-size:13px">Se abrirá a pantalla completa como una app. Las producciones continúan en el servidor aunque cierres la app.</p>`);
}
function budgetSheet() {
  const B = S.budget || {}, caps = B.provider_caps_eur || {};
  openSheet("Presupuesto", `<div class="grid g2" style="gap:10px">
      <div class="field"><label for="bm">Mensual (€)</label><input type="number" id="bm" min="1" step="1" inputmode="decimal" value="${B.monthly_eur ?? 150}"></div>
      <div class="field"><label for="bp">Máximo por documental (€)</label><input type="number" id="bp" min="1" step="1" inputmode="decimal" value="${B.per_production_eur ?? 35}"></div>
      <div class="field"><label for="bpre">Preproducción / bocetos (€)</label><input type="number" id="bpre" min="0" step="0.5" inputmode="decimal" value="${B.preproduction_eur ?? 2}"></div>
      ${["anthropic", "openai", "elevenlabs", "runway", "render"].map((k) => `<div class="field"><label for="cap-${k}">Límite ${k} por documental (€)</label><input type="number" id="cap-${k}" data-cap="${k}" min="0" step="0.5" inputmode="decimal" value="${caps[k] ?? 0}"></div>`).join("")}
    </div>
    <label class="list-row" style="padding:0;margin:4px 0 14px;cursor:pointer"><span class="grow t">Permitir vídeo IA (Runway)</span><span class="toggle"><input type="checkbox" id="bvid" ${B.allow_video_generation !== false ? "checked" : ""}><span></span></span></label>
    <button class="btn primary block" id="bsave">Guardar</button>`,
  (sh) => { sh.querySelector("#bsave").onclick = async () => {
    const caps2 = {}; sh.querySelectorAll("[data-cap]").forEach((el) => (caps2[el.dataset.cap] = +el.value));
    try { S.budget = await api("/api/budget", { method: "PUT", body: { monthly_eur: +sh.querySelector("#bm").value, per_production_eur: +sh.querySelector("#bp").value, preproduction_eur: +sh.querySelector("#bpre").value, provider_caps_eur: caps2, allow_video_generation: sh.querySelector("#bvid").checked } });
      S.cr = null; toast("Presupuesto guardado", "ok"); closeSheet(); render(); } catch (e) { toast(e.message, "err"); }
  }; });
}
function providerSheet(p) {
  if (!p) return;
  const c = S.pcheck?.[p.id];
  openSheet(p.label, `<p class="muted" style="margin-top:0">${esc(p.unlocks)}</p>
    <div class="list" style="margin-bottom:12px"><div class="list-row"><span class="grow t">Estado</span><span class="val">${c ? (c.ok ? "Operativo" : "Sin conexión") : p.configured ? "Configurado" : "Sin configurar"}</span></div>
      ${p.source ? `<div class="list-row"><span class="grow t">Origen de la clave</span><span class="val">${esc(p.source)}</span></div>` : ""}
      ${c && !c.ok && c.error ? `<div class="list-row"><span class="grow s" style="white-space:normal">${esc(c.error)}</span></div>` : ""}</div>
    ${p.keyless ? `<div class="dim">${p.env ? `Se configura en el servidor (${esc(p.env)}).` : "No requiere clave."}</div>` : `
    <div class="field"><label for="pkey">Nueva clave (se guarda cifrada y no se vuelve a mostrar)</label><input type="password" id="pkey" autocomplete="off" placeholder="${esc(p.env || "clave")}"></div>
    <div class="row"><button class="btn primary" id="psave" style="flex:1">Guardar</button>${p.source === "guardada (cifrada)" ? `<button class="btn ghost danger" id="prev">Quitar</button>` : ""}</div>`}`,
  (sh) => {
    const s = sh.querySelector("#psave"); if (s) s.onclick = async () => { try { await api(`/api/providers/${p.id}`, { method: "PUT", body: { secret: sh.querySelector("#pkey").value } }); toast("Clave guardada cifrada", "ok"); closeSheet(); await refresh(); } catch (e) { toast(e.message, "err"); } };
    const r = sh.querySelector("#prev"); if (r) r.onclick = async () => { await api(`/api/providers/${p.id}`, { method: "DELETE" }); closeSheet(); await refresh(); };
  });
}

/* ------------------------------------------------------------------ binding dispatcher + shortcuts */
function bindProdView() {
  if (S.view === "create") bindCreate();
  else if (S.view === "projects") bindProjects();
  else if (S.view === "production") { if ($(".intel-hero") || $(".intel-wait")) bindMarket(); else if ($(".ad-grid")) bindArt(); else bindStudio(); }
  else if (S.view === "watch") { const b = $("#bible"); if (b) b.onclick = bibleSheet; bindPerformance(S.prod.production.id); }
  else if (S.view === "intel") bindIntel();
  else if (S.view === "library") bindLibrary();
  else if (S.view === "settings") bindSettings();
}
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && sheetOpen()) { closeSheet(); return; }
  const t = e.target;
  if (e.metaKey || e.ctrlKey || e.altKey || (t && ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName)) || sheetOpen() || !S.user) return;
  const go = { n: "#/create", l: "#/library", p: "#/projects", h: "#/", ",": "#/settings" }[e.key.toLowerCase()];
  if (go) { location.hash = go; e.preventDefault(); return; }
  if (S.view === "production" && $(".studio")) {
    if (e.key === "ArrowRight") { stepScene(1); e.preventDefault(); }
    else if (e.key === "ArrowLeft") { stepScene(-1); e.preventDefault(); }
    else if (e.key === ".") stepFrame(1);
  }
});
