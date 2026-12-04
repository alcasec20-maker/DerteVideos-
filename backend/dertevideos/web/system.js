/* DerteVideos — providers (real status + per-provider checks), cross-container diagnostics,
   Production Director (Anthropic Managed Agent) settings and per-production chat, Blender status.
   Uses helpers from app.js / production.js. Never receives or shows API keys. */
"use strict";

const PST = { ok: ["ok", "Operativo"], not_configured: ["", "Sin configurar"], invalid_key: ["err", "Clave inválida"],
  insufficient_credit: ["warn", "Saldo o cuota insuficiente"], rate_limited: ["warn", "Límite de peticiones"],
  connection_error: ["err", "Error de conexión"], error: ["err", "Error del proveedor"], not_found: ["err", "No encontrado"], archived: ["err", "Archivado"] };

function provState(p) {
  if (p.stored_unreadable && !p.configured) return ["err", "Clave guardada ilegible: vuelve a guardarla"];
  if (p.check) return PST[p.check.status] || ["", p.check.status];
  if (p.local) return p.configured ? ["warn", "Instalado · sin comprobar"] : ["", "No instalado"];
  if (p.keyless) return ["ok", "Sin clave"];
  return p.configured ? ["warn", "Configurado · sin comprobar"] : ["", "Sin configurar"];
}

function providersSection() {
  const P = S.provs?.providers || [];
  return `<section class="section"><div class="section-head"><h2>Proveedores</h2><button class="link" id="pchk" ${S.pchecking ? "disabled" : ""}>${S.pchecking ? "Comprobando…" : "Comprobar todos"}</button></div>
    <div class="list">${P.map((p) => { const [k, l] = provState(p);
      return `<button class="list-row" data-prov="${p.id}"><span class="status-dot ${k}"></span>
        <span class="grow"><span class="t" style="display:block">${esc(p.label)}${p.local ? ` <span class="pill" style="min-height:18px;padding:0 7px;font-size:11px">local · gratis</span>` : ""}</span>
        <span class="s" style="display:block">${esc(l)}${p.source ? ` · ${esc(p.source)}` : ""}${p.check?.checked_at ? ` · ${ago(p.check.checked_at)}` : ""}</span></span>${icon("chev", "chev sm")}</button>`; }).join("")}</div>
    <div class="dim" style="font-size:12.5px;margin-top:8px">Cada comprobación es real. Anthropic y OpenAI usan una petición mínima (≈0,0001 US$) para detectar saldo insuficiente; el resto usa endpoints gratuitos. Blender hace un render de prueba. Las claves nunca se muestran.</div></section>`;
}

function providerSheet(p) {
  if (!p) return;
  const [k, l] = provState(p), c = p.check || {};
  openSheet(p.label, `<p class="muted" style="margin-top:0">${esc(p.unlocks)}</p>
    <div class="list" style="margin-bottom:12px">
      <div class="list-row"><span class="grow t">Estado</span><span class="pill ${k}">${esc(l)}</span></div>
      ${p.source ? `<div class="list-row"><span class="grow t">${p.local ? "Motor" : "Origen de la clave"}</span><span class="val">${esc(p.source)}${p.env_var ? ` (${esc(p.env_var)})` : ""}</span></div>` : ""}
      ${p.hint ? `<div class="list-row"><span class="grow t">Clave</span><span class="val mono">${esc(p.hint)}</span></div>` : ""}
      ${c.error ? `<div class="list-row"><span class="grow s" style="white-space:normal">${esc(c.error)}</span></div>` : ""}
      ${c.render_seconds ? `<div class="list-row"><span class="grow t">Render de prueba</span><span class="val">${c.render_seconds} s · ${esc(c.version || "")}</span></div>` : ""}
      ${c.credits != null ? `<div class="list-row"><span class="grow t">Créditos</span><span class="val">${esc(c.credits)}</span></div>` : ""}
      ${c.chars_left != null ? `<div class="list-row"><span class="grow t">Caracteres disponibles</span><span class="val">${fmtN ? fmtN(c.chars_left) : c.chars_left}</span></div>` : ""}
      ${p.stored_unreadable ? `<div class="list-row"><span class="grow s" style="white-space:normal;color:var(--warn)">Hay una clave guardada que este servidor no puede descifrar (se cifró con otra clave de cifrado). Vuelve a introducirla: se conservará con la clave actual.</span></div>` : ""}
    </div>
    ${p.checkable ? `<button class="btn block" id="pone" style="margin-bottom:12px">${icon("refresh", "sm")}Comprobar ahora</button>` : ""}
    ${p.keyless ? `<div class="dim" style="font-size:13px">${p.local ? "Motor local gratuito: no requiere clave API. Se detecta automáticamente (DV_BLENDER_BIN opcional)." : "No requiere clave."}</div>` : `
    <div class="field"><label for="pkey">${p.configured ? "Sustituir clave" : "Clave API"} (se guarda cifrada y no se vuelve a mostrar)</label><input type="password" id="pkey" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="${esc(p.env || "clave")}"></div>
    <div class="row"><button class="btn primary" id="psave" style="flex:1">Guardar y comprobar</button>${p.source === "guardada (cifrada)" ? `<button class="btn ghost danger" id="prev">Quitar</button>` : ""}</div>
    <p class="dim" style="font-size:12px">Si la clave está en el archivo .env del servidor no hace falta guardarla aquí. Una clave guardada aquí tiene prioridad.</p>`}`,
  (sh) => {
    const one = sh.querySelector("#pone");
    if (one) one.onclick = async () => {
      one.disabled = true; one.textContent = p.id === "blender" ? "Renderizando prueba…" : "Comprobando…";
      try { const r = await api(`/api/providers/${p.id}/check`, { method: "POST" }); S.provs = { providers: r.providers };
        const res = r.results[p.id]; toast(`${p.label}: ${(PST[res.status] || ["", res.status])[1]}`, res.ok ? "ok" : "err");
        closeSheet(); render(); providerSheet(r.providers.find((x) => x.id === p.id)); }
      catch (e) { toast(e.message, "err"); one.disabled = false; }
    };
    const s = sh.querySelector("#psave");
    if (s) s.onclick = async () => {
      const v = sh.querySelector("#pkey").value;
      if (v.trim().length < 8) { toast("Introduce la clave completa", "err"); return; }
      s.disabled = true; s.textContent = "Guardando y comprobando…";
      try { const r = await api(`/api/providers/${p.id}`, { method: "PUT", body: { secret: v } }); S.provs = { providers: r.providers };
        const res = r.check; toast(res ? `Clave guardada · ${(PST[res.status] || ["", res.status])[1]}` : "Clave guardada cifrada", !res || res.ok ? "ok" : "err");
        closeSheet(); render(); }
      catch (e) { toast(e.message, "err"); s.disabled = false; s.textContent = "Guardar y comprobar"; }
    };
    const r = sh.querySelector("#prev"); if (r) r.onclick = async () => { if (!confirm("¿Quitar la clave guardada? Si hay una en .env se usará esa.")) return; await api(`/api/providers/${p.id}`, { method: "DELETE" }); closeSheet(); await refresh(); };
  });
}

/* ---------------------------------------------------------------- director settings */
function directorSection() {
  const d = S.director || {}, a = d.agent;
  const [k, l] = !d.agent_id ? ["", "Sin configurar"] : a ? (a.archived ? ["err", "Agente archivado"] : ["ok", "Verificado"]) : ["warn", "Sin verificar"];
  return `<section class="section"><div class="section-head"><h2>Director de producción</h2><button class="link" id="dredit">Configurar</button></div>
    <div class="list">
      <div class="list-row"><span class="lic">${icon("sparkle", "sm")}</span><span class="grow"><span class="t" style="display:block">${esc(a?.name || "Agente de Anthropic Console")}</span>
        <span class="s" style="display:block">${d.agent_id ? esc(d.agent_id) : "Añade el ID del agente (agent_…)"}${a?.model ? ` · ${esc(a.model)}` : ""}</span></span><span class="pill ${k}">${esc(l)}</span></div>
      <div class="list-row"><span class="grow t">Activo en las producciones</span><span class="val">${d.enabled ? "Sí" : "No"}</span></div>
      <div class="list-row"><span class="grow t">Presupuesto por sesión · cambio máximo</span><span class="val">${money(d.session_budget_usd)} · ${money(d.max_change_usd)}</span></div>
    </div>
    <button class="btn block" id="drverify" style="margin-top:10px" ${S.drVerifying ? "disabled" : ""}>${icon("refresh", "sm")}${S.drVerifying ? "Verificando…" : "Verificar conexión con el agente"}</button></section>`;
}
function directorSheet() {
  const d = S.director || {};
  openSheet("Director de producción", `<p class="muted" style="margin-top:0;font-size:13.5px">Tu agente de Claude Console supervisa cada producción con herramientas reales de DerteVideos (estado, biblioteca, cambios de escena dentro de presupuesto, Blender, FFmpeg, proveedores). Nunca aprueba el mercado ni el estilo por ti.</p>
    <div class="field"><label for="dragent">ID del agente</label><input type="text" id="dragent" autocapitalize="off" spellcheck="false" placeholder="agent_…" value="${esc(d.agent_id || "")}"></div>
    <div class="field"><label for="drenv">ID del entorno (opcional; se reutiliza o crea automáticamente)</label><input type="text" id="drenv" autocapitalize="off" spellcheck="false" placeholder="env_…" value="${esc(d.environment_id || "")}"></div>
    <div class="grid g2" style="gap:10px">
      <div class="field"><label for="drbud">Presupuesto por sesión (USD)</label><input type="number" id="drbud" min="0.2" max="50" step="0.5" inputmode="decimal" value="${d.session_budget_usd ?? 3}"></div>
      <div class="field"><label for="drmax">Cambio máximo sin preguntarte (USD)</label><input type="number" id="drmax" min="0" max="20" step="0.5" inputmode="decimal" value="${d.max_change_usd ?? 1.5}"></div>
    </div>
    <label class="list-row" style="padding:0;margin:4px 0 14px;cursor:pointer"><span class="grow t">Activar en las producciones</span><span class="toggle"><input type="checkbox" id="dren" ${d.enabled ? "checked" : ""}><span></span></span></label>
    <button class="btn primary block" id="drsave">Guardar y verificar</button>`,
  (sh) => sh.querySelector("#drsave").onclick = async () => {
    try {
      S.director = await api("/api/director/settings", { method: "PUT", body: { agent_id: sh.querySelector("#dragent").value, environment_id: sh.querySelector("#drenv").value,
        session_budget_usd: +sh.querySelector("#drbud").value, max_change_usd: +sh.querySelector("#drmax").value, enabled: sh.querySelector("#dren").checked } });
      closeSheet(); await verifyDirector();
    } catch (e) { toast(e.message, "err"); }
  });
}
async function verifyDirector() {
  S.drVerifying = true; render();
  try { const r = await api("/api/director/verify", { method: "POST" }); S.director = r.settings;
    toast(r.result.ok ? `Director verificado: ${r.result.name} (${r.result.model})` : `Director: ${r.result.error || r.result.status}`, r.result.ok ? "ok" : "err"); }
  catch (e) { toast(e.message, "err"); }
  S.drVerifying = false; render();
}

/* ---------------------------------------------------------------- diagnostics */
function diagnosticsBlock() {
  const d = S.diag;
  if (!d) return `<button class="btn ghost block" id="diagbtn">${icon("shield", "sm")}Diagnóstico del servidor</button>`;
  return `<div class="surface"><div class="row" style="justify-content:space-between;margin-bottom:8px"><b>Diagnóstico del servidor</b><span class="pill ${d.consistent ? "ok" : "err"}">${d.consistent ? "Coherente" : "Revisar"}</span></div>
    ${d.problems.map((p) => `<div class="notice" style="margin:6px 0">${icon("alert", "sm")}<span>${esc(p)}</span></div>`).join("")}
    <div class="list">${d.processes.map((p) => `<div class="list-row" style="align-items:flex-start"><span class="grow"><span class="t" style="display:block">${p.role === "api" ? "API" : "Worker"} · ${esc(p.host)}</span>
      <span class="s" style="display:block;white-space:normal">Clave de cifrado ${esc(p.key_fingerprint)} (${esc(p.key_sources?.encryption_key || "")}) · BD ${esc(p.database)}<br>
      Variables: ${Object.entries(p.env_credentials || {}).map(([k, v]) => `${esc(k)} ${v ? "✓" : "—"}`).join(" · ")}<br>
      Blender: ${p.blender?.path ? esc(p.blender.version || p.blender.path) : "no instalado"} · modo ${esc(p.env_mode)}</span></span></div>`).join("")}</div></div>`;
}

/* ---------------------------------------------------------------- per-production director panel (Live Studio) */
function directorPanel() {
  const t = S.dirT;
  if (!t || (!t.session && !(S.director?.agent_id))) return "";
  const msgs = (t.messages || []).slice(-8);
  return `<div class="surface"><div class="section-head" style="margin-bottom:6px"><h2 style="font-size:17px">Director</h2>
      ${t.working ? `<span class="pill ai-c"><span class="d"></span>${esc(t.working.stage || "trabajando")}</span>` : t.session ? `<span class="dim" style="font-size:12px">${money(t.session.list_cost_usd)}</span>` : ""}</div>
    <ul class="activity">${msgs.map((m) => `<li><span class="status-dot ${m.type === "agent.message" ? "ok" : m.type === "session.error" ? "err" : ""}" style="margin-top:6px"></span>
      <span style="min-width:0;white-space:pre-wrap">${m.type === "agent.custom_tool_use" ? `<span class="dim">→ ${esc(m.summary.split("(")[0])}</span>` : esc(m.summary)}</span></li>`).join("") || `<li class="dim">Sin mensajes todavía</li>`}</ul>
    <div class="row" style="gap:8px;margin-top:8px"><input type="text" id="dirmsg" placeholder="Pide algo al director…" style="flex:1;min-width:0"><button class="btn sm" id="dirsend">Enviar</button></div></div>`;
}
function bindDirectorPanel(pid) {
  const b = $("#dirsend");
  if (b) b.onclick = async () => {
    const v = $("#dirmsg").value.trim(); if (!v) return;
    b.disabled = true;
    try { S.dirT = await api(`/api/productions/${pid}/director`, { method: "POST", body: { message: v } }); toast("Mensaje enviado al director", "ok"); render(); }
    catch (e) { toast(e.message, "err"); b.disabled = false; }
  };
}
