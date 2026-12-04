/* DerteVideos — Derte Intelligence UI: market report + approval, forecast charts, DerteScore,
   Inteligencia section (history, calibration, channel/YouTube settings). Shares helpers with
   production.js/app.js. Every number shown comes from the API; estimates are labelled as such. */
"use strict";

const fmtN = (v) => (v == null ? "—" : new Intl.NumberFormat("es-ES", { notation: v >= 100000 ? "compact" : "standard", maximumFractionDigits: 1 }).format(v));
const SCEN = [["pessimistic", "Pesimista", "var(--text-3)"], ["intermediate", "Intermedio", "var(--lilac)"], ["optimistic", "Optimista", "var(--orange)"]];
const REC_KIND = { "Producción altamente recomendable": "ok", "Producción recomendable": "ok", "Producción viable con modificaciones": "warn",
  "Producción de riesgo elevado": "err", "Producción no recomendable": "err" };
const HLABEL = { 1: "24 h", 2: "48 h", 7: "7 d", 15: "15 d", 30: "30 d", 60: "60 d", 90: "90 d", 180: "180 d", 365: "1 año" };

/* ---------------------------------------------------------------- forecast chart (SVG, interactive) */
function forecastChart(curves, actual, opts = {}) {
  if (!curves) return "";
  const id = "fc" + Math.random().toString(36).slice(2, 8);
  const days = curves.intermediate.map((p) => p.day);
  const all = SCEN.flatMap(([k]) => curves[k].map((p) => p.views)).concat((actual || []).map((a) => a.views || 0));
  const log = S.chartLog ?? true;
  const W = 640, H = 260, L = 52, R = 14, T = 14, B = 34;
  const xs = (d) => L + (Math.log(d) / Math.log(365)) * (W - L - R);
  const maxV = Math.max(10, ...all);
  const pos = all.filter((v) => v > 0);
  const lo = Math.pow(10, Math.floor(Math.log10(Math.max(1, Math.min(...(pos.length ? pos : [1]))))));
  const hi = Math.log10(maxV * 1.15);
  const ys = log ? (v) => T + (1 - (Math.log10(Math.max(lo, v)) - Math.log10(lo)) / (hi - Math.log10(lo) || 1)) * (H - T - B)
    : (v) => T + (1 - v / (maxV * 1.1)) * (H - T - B);
  const path = (pts) => pts.map((p, i) => `${i ? "L" : "M"}${xs(p.day).toFixed(1)},${ys(p.views).toFixed(1)}`).join("");
  const band = `M${curves.optimistic.map((p) => `${xs(p.day).toFixed(1)},${ys(p.views).toFixed(1)}`).join("L")}L${curves.pessimistic.slice().reverse().map((p) => `${xs(p.day).toFixed(1)},${ys(p.views).toFixed(1)}`).join("L")}Z`;
  const ticks = log ? [1, 10, 100, 1e3, 1e4, 1e5, 1e6, 1e7, 1e8].filter((t) => t >= lo && t <= maxV * 1.15) : [0, 0.25, 0.5, 0.75, 1].map((f) => Math.round(maxV * f));
  return `<figure class="chart" id="${id}" data-chart='${esc(JSON.stringify({ curves, actual: actual || [], log }))}'>
    <div class="chart-head"><div class="legend">${SCEN.map(([k, l, c]) => `<span><i style="background:${c}"></i>${l}</span>`).join("")}${(actual || []).length ? `<span><i style="background:var(--green)"></i>Real</span>` : ""}</div>
      <div class="seg sm" role="radiogroup" aria-label="Escala"><button type="button" class="${log ? "on" : ""}" data-scale="log">Log</button><button type="button" class="${log ? "" : "on"}" data-scale="lin">Lineal</button></div></div>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Visualizaciones acumuladas estimadas: pesimista, intermedio y optimista">
      ${ticks.map((t) => `<line x1="${L}" x2="${W - R}" y1="${ys(t).toFixed(1)}" y2="${ys(t).toFixed(1)}" class="grid"/><text x="${L - 8}" y="${(ys(t) + 4).toFixed(1)}" class="ax" text-anchor="end">${fmtN(t)}</text>`).join("")}
      ${days.map((d) => `<text x="${xs(d).toFixed(1)}" y="${H - 12}" class="ax" text-anchor="middle">${HLABEL[d]}</text>`).join("")}
      <path d="${band}" class="band"/>
      ${SCEN.map(([k, , c]) => `<path d="${path(curves[k])}" fill="none" stroke="${c}" stroke-width="${k === "intermediate" ? 2.5 : 1.6}" stroke-linecap="round"/>`).join("")}
      ${(actual || []).filter((a) => a.views != null).map((a) => `<circle cx="${xs(Math.max(1, a.age_days)).toFixed(1)}" cy="${ys(a.views).toFixed(1)}" r="4.5" class="act"><title>${fmtN(a.views)} reales a los ${a.age_days.toFixed(1)} días</title></circle>`).join("")}
      <line class="cursor" x1="0" x2="0" y1="${T}" y2="${H - B}" style="display:none"/>
      <rect x="${L}" y="${T}" width="${W - L - R}" height="${H - T - B}" fill="transparent" class="hit"/>
    </svg>
    <div class="tip" hidden></div>
    ${opts.caption ? `<figcaption>${opts.caption}</figcaption>` : ""}
  </figure>`;
}
function bindCharts(root = document) {
  root.querySelectorAll(".chart").forEach((fig) => {
    const data = JSON.parse(fig.dataset.chart);
    fig.querySelectorAll("[data-scale]").forEach((b) => (b.onclick = () => { S.chartLog = b.dataset.scale === "log"; softRender(); }));
    const svg = fig.querySelector("svg"), hit = fig.querySelector(".hit"), tip = fig.querySelector(".tip"), cur = fig.querySelector(".cursor");
    const days = data.curves.intermediate.map((p) => p.day);
    const show = (clientX) => {
      const r = svg.getBoundingClientRect(), x = ((clientX - r.left) / r.width) * 640;
      const L = 52, R = 14, xs = (d) => L + (Math.log(d) / Math.log(365)) * (640 - L - R);
      let best = 0; days.forEach((d, i) => { if (Math.abs(xs(d) - x) < Math.abs(xs(days[best]) - x)) best = i; });
      const d = days[best];
      cur.setAttribute("x1", xs(d)); cur.setAttribute("x2", xs(d)); cur.style.display = "";
      const act = data.actual.filter((a) => a.horizon_days === d).pop();
      tip.innerHTML = `<b>${HLABEL[d]}</b>${SCEN.map(([k, l]) => `<span>${l}<b>${fmtN(data.curves[k][best].views)}</b></span>`).join("")}${act ? `<span style="color:var(--green)">Real<b>${fmtN(act.views)}</b></span>` : ""}`;
      tip.hidden = false;
      tip.style.left = `${Math.min(r.width - 150, Math.max(0, (xs(d) / 640) * r.width - 70))}px`;
    };
    hit.addEventListener("pointermove", (e) => show(e.clientX));
    hit.addEventListener("pointerdown", (e) => show(e.clientX));
    hit.addEventListener("pointerleave", () => { tip.hidden = true; cur.style.display = "none"; });
  });
}

function scoreRing(v, size = 112) {
  const p = Math.max(0, Math.min(100, v || 0));
  return `<div class="dscore" style="--p:${p};width:${size}px;height:${size}px" role="img" aria-label="DerteScore ${p} de 100"><div><b>${p}</b><span>DerteScore</span></div></div>`;
}

/* ---------------------------------------------------------------- market report inside a production */
function marketView(o) {
  const m = o.market || {}, rep = m.report;
  const waiting = m.status !== "awaiting";
  if (waiting || !rep) {
    const t = o.tasks.find((x) => x.key === "market_intelligence");
    if (["blocked", "failed"].includes(m.status) || ["needs_input", "failed"].includes(o.production.status)) {
      return `${o.blockers.length ? blockerCard(o) : ""}<div class="intel-wait"><div class="orb ai" style="background:linear-gradient(135deg,#8a4b2c,var(--orange))">${icon("alert", "lg")}</div>
        <h2>Análisis de mercado detenido</h2><p class="muted">${esc(m.error || (o.blockers[0] || {}).message || t?.error || "La producción necesita tu intervención.")}</p>
        <p class="dim" style="font-size:13px">No se ha gastado nada en producción audiovisual. Resuelve el problema y pulsa Reanudar: continuará desde el análisis sin repetir lo ya hecho.</p></div>`;
    }
    return `${o.blockers.length ? blockerCard(o) : ""}
      <div class="intel-wait">
        <div class="orb ai">${icon("brain", "lg")}</div>
        <div style="color:var(--lilac);font-size:12.5px;font-weight:650;letter-spacing:.06em;text-transform:uppercase">Derte Intelligence${m.round ? ` · ronda ${m.round}` : ""}</div>
        <h2>Analizando el mercado antes de invertir</h2>
        <p class="muted">Competencia, demanda, rendimiento de documentales similares, previsión de audiencia y rentabilidad.
          No se genera ningún recurso de pago hasta que apruebes la propuesta.</p>
        <div class="progress indet" style="max-width:320px;margin:18px auto 8px"><i></i></div>
        <div class="dim" style="font-size:13px">${esc(t?.stage || (m.status === "queued" ? "en cola" : "preparando"))}</div>
        <p class="dim" style="font-size:12.5px;margin-top:18px">Puedes cerrar la app: el análisis continúa en el servidor y te avisaremos.</p>
      </div>`;
  }
  const s = rep.score, pr = rep.prediction, u = rep.uncertainty, e = rep.economics, an = rep.analysis || {}, stg = rep.strategy || {};
  const pick = S.mkTitle ?? null;
  return `
  ${o.blockers.length ? blockerCard(o) : ""}
  <div class="intel-hero">
    ${scoreRing(s.value)}
    <div style="min-width:0">
      <div style="color:var(--lilac);font-size:12.5px;font-weight:650;letter-spacing:.06em;text-transform:uppercase">Derte Intelligence · ronda ${m.round}</div>
      <h2>${esc(rep.topic)}</h2>
      <span class="pill ${REC_KIND[s.recommendation] || ""}" style="margin-top:6px"><span class="d"></span>${esc(s.recommendation)}</span>
      <p class="muted" style="margin:10px 0 0;font-size:14px">${esc(an.summary || "")}</p>
      ${s.capped ? `<p class="dim" style="font-size:12.5px">${esc(s.capped)}</p>` : ""}
    </div>
  </div>
  <div class="intel-grid">
    <section class="surface">
      <div class="section-head" style="margin:0 0 6px"><h2 style="font-size:17px">Previsión de visualizaciones</h2><span class="pill ${u.level === "alta" ? "ok" : u.level === "media" ? "warn" : "err"}">Confianza ${esc(u.level)}</span></div>
      ${pr.sufficient ? forecastChart(pr.curves, null, { caption: `Cohorte: ${esc(pr.cohort_rule)} · ${pr.cohort_size} vídeos${pr.own_uploads_used ? ` + ${pr.own_uploads_used} propios` : ""}. Estimación, no dato.` })
        + `<div class="htable">${[1, 7, 30, 90, 365].map((d) => { const i = pr.curves.intermediate.findIndex((p) => p.day === d);
          return `<div><span>${HLABEL[d]}</span><b>${fmtN(pr.curves.intermediate[i].views)}</b><small>${fmtN(pr.curves.pessimistic[i].views)}–${fmtN(pr.curves.optimistic[i].views)}</small></div>`; }).join("")}</div>`
        : `<div class="notice">${icon("alert", "sm")}<span>${esc(pr.reason)}</span></div>`}
      ${u.reasons.length ? `<ul class="reasons">${u.reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>` : ""}
    </section>
    <section class="surface">
      <div class="section-head" style="margin:0 0 10px"><h2 style="font-size:17px">Economía</h2><button class="link" id="econ">Detalle</button></div>
      <div class="kv"><span>Coste estimado total</span><b>${money(e.total_usd)}</b><span>Presupuesto máximo</span><b>${money(o.production.budget_usd)}</b>
        <span>Ahorro por reutilización</span><b>${money(e.reuse_savings_usd)}</b><span>Análisis de mercado</span><b>${money(e.analysis_usd)}</b>
        ${e.scenarios ? `<span>Coste por 1.000 visualizaciones</span><b>${money(e.scenarios.intermediate.cost_per_1000_views_usd)}</b>
        <span>Ingresos 1 año (intermedio)</span><b>${e.monetized ? money(e.scenarios.intermediate.revenue_365_usd) : "0 US$"}</b>` : ""}
        <span>Punto de equilibrio (RPM medio)</span><b>${fmtN(e.breakeven_views.mid)} visualizaciones</b></div>
      ${e.monetization_note ? `<div class="notice" style="margin-top:10px">${icon("alert", "sm")}<span>${esc(e.monetization_note)}</span></div>` : ""}
    </section>
  </div>
  <section class="section"><div class="section-head"><h2>DerteScore</h2><button class="link" id="scoreinfo">Cómo se calcula</button></div>
    <div class="comp-list">${Object.entries(rep.components).sort((a, b) => b[1].weight - a[1].weight).map(([k, c]) => `
      <button class="comp" data-comp="${k}"><span class="nm">${esc(c.label)}<small>${esc({ datos: "datos", "estimación": "estimación", IA: "valoración IA" }[c.source] || c.source)} · peso ${Math.round(c.weight * 100)}%</small></span>
        <span class="bar"><i style="width:${c.value}%" class="${c.source === "IA" ? "ai" : ""}"></i></span><b>${c.value}</b></button>`).join("")}</div>
    ${s.excluded.length ? `<p class="dim" style="font-size:12.5px;margin-top:8px">Sin datos (peso redistribuido): ${esc(s.excluded.map((x) => x.label).join(", "))}.</p>` : ""}
    <p class="dim" style="font-size:12.5px">${esc(s.note)}</p></section>
  <section class="section"><div class="section-head"><h2>Competencia</h2><span class="dim" style="font-size:12.5px">${rep.competition.search_totals.length ? `~${fmtN(Math.max(...rep.competition.search_totals))} resultados (aprox.)` : ""}</span></div>
    ${rep.competition.top.length ? `<div class="list">${rep.competition.top.slice(0, 8).map((v) => `<a class="list-row" href="${esc(v.url)}" target="_blank" rel="noopener noreferrer">
      <span class="grow"><span class="t" style="display:block;white-space:normal">${esc(v.title)}</span><span class="s" style="display:block">${esc(v.channel_title)} · ${v.channel_subscribers != null ? fmtN(v.channel_subscribers) + " suscr." : "suscr. ocultos"} · hace ${Math.round(v.age_days || 0)} d</span></span>
      <span class="val">${fmtN(v.views)}</span></a>`).join("")}</div>
      ${rep.competition.top.length > 8 ? `<button class="btn ghost block" id="allcomp" style="margin-top:8px">Ver los ${rep.competition.top.length} comparables</button>` : ""}`
      : `<div class="notice">${icon("alert", "sm")}<span>Sin datos de competencia: ${esc(rep.sources.youtube?.error || "fuente no disponible")}</span></div>`}
  </section>
  <section class="section"><div class="section-head"><h2>Mercado y audiencia</h2></div>
    <div class="list">${[["Demanda", an.assessments?.demand], ["Tendencia", an.assessments?.trend], ["Competencia", an.assessments?.competition], ["Saturación", an.assessments?.saturation],
      ["Rendimiento de similares", an.assessments?.similar_performance], ["Potencial de viralización", an.assessments?.viral_potential], ["Estacionalidad", an.assessments?.seasonality],
      ["Relevancia futura", an.assessments?.future_relevance], ["Monetización", an.assessments?.monetization], ["Público", an.audience ? `${an.audience.profile} · ${an.audience.language} · ${an.audience.geography}` : ""],
      ["Limitaciones de los datos", an.assessments?.data_limitations]].filter(([, v]) => v).map(([k, v]) => `<div class="list-row" style="align-items:flex-start"><span class="grow"><span class="t" style="display:block">${k}</span><span class="s" style="display:block;white-space:normal">${esc(v)}</span></span></div>`).join("")}</div>
    ${rep.demand?.monthly_avg ? `<p class="dim" style="font-size:12.5px;margin-top:8px">Interés público (Wikipedia «${esc(rep.wiki?.title)}»): ${fmtN(Math.round(rep.demand.monthly_avg))} vistas/mes${rep.demand.trend_pct != null ? `, ${rep.demand.trend_pct > 0 ? "+" : ""}${rep.demand.trend_pct}% en el último semestre` : ""}.</p>` : ""}
  </section>
  ${(an.differentiation || []).length ? `<section class="section"><div class="section-head"><h2>Diferenciación</h2></div><ul class="reasons big">${an.differentiation.map((d) => `<li>${esc(d)}</li>`).join("")}</ul></section>` : ""}
  ${(an.alternatives || []).length ? `<section class="section"><div class="section-head"><h2>Alternativas sugeridas</h2></div>
    <div class="list">${an.alternatives.map((a, i) => `<button class="list-row" data-alt="${i}"><span class="lic">${icon("sparkle", "sm")}</span><span class="grow"><span class="t" style="display:block;white-space:normal">${esc(a.topic)}</span><span class="s" style="display:block;white-space:normal">${esc(a.why)}</span></span><span class="val">Analizar</span></button>`).join("")}</div></section>` : ""}
  <section class="section"><div class="section-head"><h2>Estrategia</h2><button class="link" id="strat">Ver completa</button></div>
    <div class="lbl" style="font-size:13px;color:var(--text-2);margin-bottom:8px">Elige el título (se transmite a guion y montaje)</div>
    <div class="list">${(stg.titles || []).map((t) => `<button class="list-row" data-title="${esc(t)}"><span class="grow t" style="white-space:normal">${esc(t)}</span>${pick === t ? icon("check") : ""}</button>`).join("")}</div>
    ${stg.hook_30s ? `<div class="surface" style="margin-top:12px"><div class="dim" style="font-size:12px;margin-bottom:4px">Gancho · primeros 30 s</div><div style="font-family:Georgia,serif;font-size:15.5px;line-height:1.5">${esc(stg.hook_30s)}</div></div>` : ""}
  </section>
  <section class="section"><div class="section-head"><h2>Fuentes y metodología</h2><button class="link" id="method">Metodología</button></div>
    <div class="list">${Object.values(rep.sources).map((x) => `<div class="list-row"><span class="status-dot ${x.ok ? "ok" : "err"}"></span><span class="grow"><span class="t" style="display:block">${esc(x.label)}</span>
      <span class="s" style="display:block;white-space:normal">${x.ok ? `${x.items != null ? x.items + " elementos · " : ""}${x.quota_units != null ? x.quota_units + " unidades de cuota · " : ""}${x.article ? esc(x.article.title) : ""}` : esc(x.error || "no disponible")}</span></span></div>`).join("")}</div>
    <p class="dim" style="font-size:12.5px;margin-top:8px">Actualizado ${new Date(rep.updated_at).toLocaleString("es-ES")} · modelo ${esc(rep.model_version)} · ${esc(rep.calibration?.status || "")}</p></section>
  ${(m.history || []).length > 1 ? `<section class="section"><div class="section-head"><h2>Rondas de análisis</h2></div><div class="list">${m.history.map((h) => `<div class="list-row"><span class="grow t">Ronda ${h.round}</span><span class="val">${h.score ?? "—"} · ${esc(h.decision || "pendiente")}</span></div>`).join("")}</div></section>` : ""}
  <div class="feedback glass">
    <label for="mkfb" class="sr">Modificaciones</label>
    <textarea id="mkfb" rows="2" maxlength="3000" placeholder="Modificar: «Enfócalo en la vida cotidiana de los legionarios»">${esc(S.mkFb || "")}</textarea>
    <div class="row" style="margin-top:10px;gap:8px">
      <button class="btn sm" id="mkmod" ${S.mkBusy ? "disabled" : ""}>${icon("refresh", "sm")}Modificar y reanalizar</button>
      <button class="btn sm ghost danger" id="mkrej" ${S.mkBusy ? "disabled" : ""}>Rechazar</button>
      <span class="spacer"></span>
      <button class="btn ai" id="mkok" ${S.mkBusy ? "disabled" : ""}>${icon("check", "sm")}Aprobar y producir</button>
    </div>
    <div class="dim" style="font-size:12px;margin-top:6px">Al aprobar comienza la preproducción artística (bocetos con su propio presupuesto). El vídeo de pago solo empieza tras aprobar el estilo.</div>
  </div>`;
}
function bindMarket() {
  const o = S.prod, id = o.production.id, rep = o.market?.report;
  bindCharts();
  if (!rep) return;
  document.querySelectorAll("[data-title]").forEach((b) => (b.onclick = () => { S.mkTitle = S.mkTitle === b.dataset.title ? null : b.dataset.title; softRender(); }));
  const fb = $("#mkfb"); if (fb) fb.oninput = () => (S.mkFb = fb.value);
  const act = async (action, body, ok) => {
    S.mkBusy = true; render();
    try { S.prod = await api(`/api/productions/${id}/market/${action}`, { method: "POST", body }); S.mkFb = ""; S.mkTitle = null; toast(ok, "ok"); }
    catch (e) { toast(e.message, "err"); }
    S.mkBusy = false; render();
  };
  const okb = $("#mkok"); if (okb) okb.onclick = () => act("approve", { title: S.mkTitle, notes: S.mkFb || "" }, "Aprobado · comienza la dirección artística");
  const mod = $("#mkmod"); if (mod) mod.onclick = () => { if ((S.mkFb || "").trim().length < 4) { toast("Describe la modificación", "err"); $("#mkfb").focus(); return; } act("modify", { instruction: S.mkFb }, "Reanalizando con tus cambios"); };
  const rej = $("#mkrej"); if (rej) rej.onclick = () => { if (confirm("¿Descartar esta propuesta? No se habrá gastado nada en producción audiovisual.")) act("reject", {}, "Propuesta descartada"); };
  document.querySelectorAll("[data-alt]").forEach((b) => (b.onclick = () => {
    const a = rep.analysis.alternatives[+b.dataset.alt];
    if (confirm(`¿Reanalizar con la alternativa «${a.topic}»?`)) act("modify", { instruction: `Analiza esta alternativa: ${a.topic}. ${a.why}`, new_idea: `${a.topic}. ${o.production.command}` }, "Analizando la alternativa");
  }));
  const ec = $("#econ"); if (ec) ec.onclick = () => econSheet(rep, o);
  const si = $("#scoreinfo"); if (si) si.onclick = () => scoreSheet(rep);
  document.querySelectorAll("[data-comp]").forEach((b) => (b.onclick = () => { const c = rep.components[b.dataset.comp];
    openSheet(c.label, `<div class="row" style="gap:8px;margin-bottom:10px"><span class="pill">${c.value}/100</span><span class="pill">${esc(c.source)}</span><span class="pill">peso ${Math.round(c.weight * 100)}%</span></div><p>${esc(c.why)}</p>`); }));
  const st = $("#strat"); if (st) st.onclick = () => strategySheet(rep.strategy);
  const me = $("#method"); if (me) me.onclick = () => openSheet("Metodología", `<pre class="method">${esc(rep.methodology)}</pre><h3 style="font-size:15px">Hipótesis</h3><ul class="reasons">${rep.hypotheses.map((h) => `<li>${esc(h)}</li>`).join("")}</ul>`);
  const ac = $("#allcomp"); if (ac) ac.onclick = () => openSheet("Comparables", `<div class="list">${rep.competition.top.map((v) => `<a class="list-row" href="${esc(v.url)}" target="_blank" rel="noopener noreferrer"><span class="grow"><span class="t" style="display:block;white-space:normal">${esc(v.title)}</span><span class="s" style="display:block">${esc(v.channel_title)} · ${v.channel_subscribers != null ? fmtN(v.channel_subscribers) : "?"} suscr. · ${Math.round(v.age_days || 0)} d</span></span><span class="val">${fmtN(v.views)}</span></a>`).join("")}</div>`);
}
function econSheet(rep, o) {
  const e = rep.economics, L = { llm: "IA (Claude)", tts: "Narración", image_gen: "Imágenes", video_gen: "Animaciones / vídeo IA", vision_embeddings: "Análisis visual", render: "Renderizado" };
  openSheet("Análisis económico", `
    <div class="list">${Object.entries(e.lines).map(([k, v]) => `<div class="list-row" style="min-height:44px"><span class="grow t">${esc(L[k] || k)}</span><span class="val">${money(v)}</span></div>`).join("")}
      <div class="list-row" style="min-height:44px"><span class="grow t">Bocetos de preproducción</span><span class="val">${money(e.preproduction_usd)}</span></div>
      <div class="list-row" style="min-height:44px"><span class="grow t">Análisis de mercado</span><span class="val">${money(e.analysis_usd)}</span></div>
      <div class="list-row" style="min-height:44px"><span class="grow t">Ahorro por reutilización</span><span class="val">−${money(e.reuse_savings_usd)}</span></div>
      <div class="list-row" style="min-height:44px"><span class="grow t"><b>Total estimado</b></span><span class="val"><b>${money(e.total_usd)}</b></span></div></div>
    <h3 style="font-size:15px;margin:16px 0 8px">RPM supuesto (USD por 1.000 visualizaciones)</h3>
    <div class="kv"><span>Bajo / medio / alto</span><b>${e.rpm_usd.low} / ${e.rpm_usd.mid} / ${e.rpm_usd.high}</b>${Object.entries(e.breakeven_views).map(([k, v]) => `<span>Equilibrio con RPM ${k}</span><b>${fmtN(v)} visualizaciones</b>`).join("")}</div>
    ${e.scenarios ? `<h3 style="font-size:15px;margin:16px 0 8px">Escenarios a 1 año</h3><div class="list">${SCEN.map(([k, l]) => { const x = e.scenarios[k];
      return `<div class="list-row" style="align-items:flex-start"><span class="grow"><span class="t" style="display:block">${l} · ${fmtN(x.views_365)} visualizaciones</span>
        <span class="s" style="display:block;white-space:normal">Coste/1.000: ${money(x.cost_per_1000_views_usd)} · ingresos ${e.monetized ? money(x.revenue_365_usd) : `0 US$ (hipotético si monetizado: ${money(x.hypothetical_revenue_365_usd)})`}${x.roi != null ? ` · retorno ${Math.round(x.roi * 100)}%` : ""}</span></span></div>`; }).join("")}</div>` : ""}
    ${e.monetization_note ? `<div class="notice" style="margin-top:12px">${icon("alert", "sm")}<span>${esc(e.monetization_note)}</span></div>` : ""}
    <ul class="reasons" style="margin-top:12px">${e.assumptions.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>`);
}
function scoreSheet(rep) {
  openSheet("Cómo se calcula el DerteScore", `<p class="muted" style="margin-top:0">${esc(rep.score.note)} Cada componente indica si procede de datos, de la estimación de costes o de una valoración cualitativa de la IA. Los pesos se ajustan en Inteligencia → Ajustes.</p>
    <div class="list">${Object.entries(rep.score.weights).map(([k, w]) => `<div class="list-row" style="align-items:flex-start"><span class="grow"><span class="t" style="display:block">${esc(rep.components[k]?.label || k)} · ${Math.round(w * 100)}%</span><span class="s" style="display:block;white-space:normal">${esc(rep.components[k]?.why || "")}</span></span></div>`).join("")}</div>
    <h3 style="font-size:15px;margin:16px 0 8px">Recomendación</h3><div class="kv"><span>≥ 80</span><b>Altamente recomendable</b><span>65–79</span><b>Recomendable</b><span>50–64</span><b>Viable con modificaciones</b><span>35–49</span><b>Riesgo elevado</b><span>&lt; 35</span><b>No recomendable</b></div>`);
}
function strategySheet(s) {
  const li = (arr) => `<ul class="reasons">${(arr || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;
  openSheet("Estrategia de publicación", `
    <h3 class="sh">Títulos</h3>${li(s.titles)}
    <h3 class="sh">Miniaturas</h3><div class="list">${(s.thumbnails || []).map((t) => `<div class="list-row" style="align-items:flex-start"><span class="grow"><span class="t" style="display:block;white-space:normal">${esc(t.concept)}</span><span class="s" style="display:block;white-space:normal">${esc(t.composition)}${t.text_overlay ? ` · texto: «${esc(t.text_overlay)}»` : ""}</span></span></div>`).join("")}</div>
    <h3 class="sh">Gancho (30 s)</h3><p>${esc(s.hook_30s)}</p>
    <h3 class="sh">Estructura · ${esc(s.recommended_duration_min)} min recomendados</h3><div class="list">${(s.structure || []).map((p) => `<div class="list-row"><span class="grow"><span class="t" style="display:block">${esc(p.part)}</span><span class="s" style="display:block;white-space:normal">${esc(p.purpose)}</span></span><span class="val">${esc(p.minutes)} min</span></div>`).join("")}</div>
    <h3 class="sh">Retención</h3>${li(s.retention_strategy)}<h3 class="sh">Momentos de mayor impacto</h3>${li(s.key_moments)}
    <h3 class="sh">Shorts derivados</h3><div class="list">${(s.shorts || []).map((x) => `<div class="list-row" style="align-items:flex-start"><span class="grow"><span class="t" style="display:block;white-space:normal">${esc(x.title)}</span><span class="s" style="display:block;white-space:normal">${esc(x.moment)} · ${esc(x.hook)}</span></span></div>`).join("")}</div>
    <h3 class="sh">Descripción</h3><p style="white-space:pre-wrap">${esc(s.description)}</p>
    <h3 class="sh">Palabras clave</h3><div class="chips" style="flex-wrap:wrap">${(s.keywords || []).map((k) => `<span class="chip" style="cursor:default">${esc(k)}</span>`).join("")}</div>
    <h3 class="sh">Publicación</h3><div class="kv">${Object.entries(s.publishing || {}).map(([k, v]) => `<span>${esc({ timing: "Momento", cadence: "Cadencia", playlists: "Listas", community: "Comunidad" }[k] || k)}</span><b style="text-align:left;font-weight:500">${esc(v)}</b>`).join("")}</div>`);
}

/* ---------------------------------------------------------------- performance block (watch screen) */
function performanceBlock(perf, o) {
  const rep = o.market?.report;
  const pv = perf?.published;
  const curves = (perf?.predictions || []).length ? { pessimistic: perf.predictions.map((p) => ({ day: p.horizon_days, views: p.pessimistic })),
    intermediate: perf.predictions.map((p) => ({ day: p.horizon_days, views: p.intermediate })), optimistic: perf.predictions.map((p) => ({ day: p.horizon_days, views: p.optimistic })) } : null;
  const last = (perf?.outcomes || []).slice(-1)[0];
  const an = last?.analytics || {};
  return `<section class="section"><div class="section-head"><h2>Rendimiento en YouTube</h2>${pv ? `<a href="https://www.youtube.com/watch?v=${esc(pv.youtube_video_id)}" target="_blank" rel="noopener noreferrer">Abrir</a>` : ""}</div>
    ${pv ? `<div class="surface">
        ${curves ? forecastChart(curves, perf.outcomes, { caption: "Previsión aprobada frente a resultados reales." }) : `<p class="muted">Esta producción no tiene una previsión numérica (datos insuficientes al analizarla).</p>`}
        <div class="kv" style="margin-top:10px">${last ? `<span>Visualizaciones</span><b>${fmtN(last.views)}</b><span>Edad</span><b>${last.age_days.toFixed(1)} días</b>` : `<span>Estado</span><b>Esperando la primera lectura</b>`}
          ${an.averageViewDuration != null ? `<span>Duración media vista</span><b>${dur(an.averageViewDuration)}</b>` : ""}${an.averageViewPercentage != null ? `<span>Retención media</span><b>${Math.round(an.averageViewPercentage)}%</b>` : ""}
          ${an.estimatedMinutesWatched != null ? `<span>Tiempo de reproducción</span><b>${fmtN(Math.round(an.estimatedMinutesWatched / 60))} h</b>` : ""}${an.subscribersGained != null ? `<span>Suscriptores obtenidos</span><b>${fmtN(an.subscribersGained)}</b>` : ""}
          ${an.estimatedRevenue != null ? `<span>Ingresos reales</span><b>${money(an.estimatedRevenue)}</b>` : ""}
          ${pv.next_check_at ? `<span>Próxima lectura</span><b>${new Date(pv.next_check_at).toLocaleDateString("es-ES")}</b>` : ""}</div>
        ${an.traffic_sources ? `<h3 style="font-size:14px;margin:14px 0 6px">Fuentes de tráfico</h3><div class="kv">${Object.entries(an.traffic_sources).sort((a, b) => b[1].views - a[1].views).slice(0, 6).map(([k, v]) => `<span>${esc(k)}</span><b>${fmtN(v.views)}</b>`).join("")}</div>` : ""}
        ${last && !Object.keys(an).length ? `<p class="dim" style="font-size:12.5px;margin-top:10px">Solo estadísticas públicas. Conecta tu canal en Inteligencia para retención, tiempo de reproducción, tráfico e ingresos. Impresiones y CTR no están disponibles en la API de YouTube.</p>` : ""}
        ${pv.last_error ? `<div class="notice" style="margin-top:10px">${icon("alert", "sm")}<span>${esc(pv.last_error)}</span></div>` : ""}
      </div>`
      : `<div class="surface"><p class="muted" style="margin-top:0">Cuando lo publiques, pega aquí el enlace. DerteVideos leerá sus resultados reales (24 h, 48 h, 7, 15, 30, 60, 90, 180 y 365 días) y los comparará con la previsión${rep?.prediction?.sufficient ? "" : ""}.</p>
        <div class="row" style="gap:8px"><input type="url" id="yturl" inputmode="url" placeholder="https://youtu.be/…" style="flex:1;min-width:0"><button class="btn primary" id="ytlink">Vincular</button></div></div>`}
  </section>`;
}
function bindPerformance(pid) {
  bindCharts();
  const b = $("#ytlink");
  if (b) b.onclick = async () => {
    b.disabled = true;
    try { S.perf = await api(`/api/productions/${pid}/publication`, { method: "POST", body: { url: $("#yturl").value } }); toast("Vídeo vinculado · seguimiento programado", "ok"); render(); }
    catch (e) { toast(e.message, "err"); b.disabled = false; }
  };
}

/* ---------------------------------------------------------------- Inteligencia section */
async function loadIntel() {
  [S.intelSet, S.intelHist, S.intelCal] = await Promise.all([api("/api/intel/settings"), api("/api/intel/analyses"), api("/api/intel/calibration")]);
  const q = new URLSearchParams((location.hash.split("?")[1]) || "");
  const yt = q.get("youtube");
  if (yt) {
    toast({ ok: "Canal de YouTube conectado", denied: "Autorización cancelada", no_refresh: "Google no devolvió un token permanente; vuelve a intentarlo", error_state: "La autorización caducó; inténtalo de nuevo" }[yt] || "No se pudo conectar YouTube", yt === "ok" ? "ok" : "err");
    history.replaceState(null, "", "#/intel");
  }
}
function intelView() {
  const st = S.intelSet || {}, hist = S.intelHist || [], cal = S.intelCal || { horizons: {} };
  const dec = { approved: ["ok", "Aprobado"], modified: ["", "Modificado"], rejected: ["err", "Rechazado"] };
  return {
    title: "Inteligencia",
    html: `<div class="intel-intro"><div class="orb ai sm">${icon("brain")}</div><div><h2>Derte Intelligence</h2><p class="muted">Decide qué documentales merece la pena producir antes de invertir. Cada propuesta pasa por un análisis de mercado obligatorio.</p></div></div>
    <section class="section"><div class="section-head"><h2>Tu canal</h2><button class="link" id="chedit">Editar</button></div>
      <div class="list">
        <div class="list-row"><span class="grow t">Tipo</span><span class="val">${st.channel_mode === "consolidado" ? `Consolidado${st.subscribers ? ` · ${fmtN(st.subscribers)} suscriptores` : ""}` : "Nuevo (sin audiencia)"}</span></div>
        <div class="list-row"><span class="grow t">Monetizado</span><span class="val">${st.monetized ? "Sí" : "No"}</span></div>
        <div class="list-row"><span class="grow t">Idioma y región</span><span class="val">${esc(st.language)} · ${esc(st.region)}</span></div>
        <div class="list-row"><span class="grow t">Presupuesto por análisis</span><span class="val">${eur(st.analysis_eur)}</span></div>
        <div class="list-row"><span class="lic">${icon("yt", "sm")}</span><span class="grow"><span class="t" style="display:block">YouTube Analytics</span><span class="s" style="display:block;white-space:normal">${st.youtube_connected ? `Conectado (solo lectura${st.youtube_monetary ? ", con ingresos" : ""})` : st.oauth_available ? "Conecta tu canal para aprender de tus resultados reales" : "El servidor necesita credenciales OAuth de Google (ver documentación)"}</span></span>
          ${st.youtube_connected ? `<button class="btn sm ghost danger" id="ytdis">Desconectar</button>` : st.oauth_available ? `<a class="btn sm" href="/api/youtube/connect?monetary=${st.monetized ? 1 : 0}">Conectar</a>` : ""}</div>
      </div>
      <button class="btn ghost block" id="wedit" style="margin-top:10px">${icon("settings", "sm")}Pesos del DerteScore y RPM</button></section>
    <section class="section"><div class="section-head"><h2>Precisión de las previsiones</h2></div>
      <div class="surface"><p class="muted" style="margin-top:0;font-size:14px">${esc(cal.status || "")}</p>
        <div class="htable">${[1, 7, 30, 90, 365].map((h) => { const e = cal.horizons[h] || { n: 0 };
          return `<div><span>${HLABEL[h]}</span><b>${e.n}</b><small>${e.n ? `error ×${(10 ** e.median_abs_log10_error).toFixed(1)} · ${Math.round(e.coverage * 100)}% en rango` : "sin datos"}</small></div>`; }).join("")}</div>
        ${Object.keys(cal.factors || {}).length ? `<p class="dim" style="font-size:12.5px">Factores de corrección activos: ${Object.entries(cal.factors).map(([h, f]) => `${HLABEL[h]} ×${f}`).join(" · ")}</p>` : ""}
        ${Object.values(cal.horizons).some((e) => e.improving != null) ? `<p class="dim" style="font-size:12.5px">${Object.entries(cal.horizons).filter(([, e]) => e.improving != null).map(([h, e]) => `${HLABEL[h]}: ${e.improving ? "mejorando" : "sin mejora"} (${e.error_trend.older}→${e.error_trend.recent})`).join(" · ")}</p>` : ""}
      </div>
      ${(cal.tracked || []).length ? `<div class="list" style="margin-top:10px">${cal.tracked.map((t) => `<a class="list-row" href="#/watch/${t.production_id}"><span class="lic">${icon("yt", "sm")}</span><span class="grow"><span class="t" style="display:block">${esc(t.title || t.youtube_video_id)}</span><span class="s" style="display:block">${t.views != null ? `${fmtN(t.views)} visualizaciones · ${t.age_days.toFixed(0)} d` : "pendiente de primera lectura"}${t.last_error ? " · ⚠ " + esc(t.last_error) : ""}</span></span>${icon("chev", "chev sm")}</a>`).join("")}</div>` : ""}
    </section>
    <section class="section"><div class="section-head"><h2>Historial de análisis</h2></div>
      ${hist.length ? `<div class="list">${hist.map((a) => { const d = dec[a.decision] || ["info", a.production_status === "cancelled" ? "Cancelado" : "Pendiente"];
        return `<a class="list-row" href="#/production/${a.production_id}"><span class="dmini" style="--p:${a.score || 0}">${a.score ?? "—"}</span>
          <span class="grow"><span class="t" style="display:block;white-space:normal">${esc(a.topic || a.idea)}</span><span class="s" style="display:block">${esc(a.recommendation || "")} · ${a.v365 ? `~${fmtN(a.v365.intermediate)}/año` : "sin previsión"} · ${ago(a.created_at)}</span></span>
          <span class="pill ${d[0]}">${d[1]}</span></a>`; }).join("")}</div>`
        : `<div class="empty"><div class="em-ic">${icon("brain")}</div><h3>Aún no hay análisis</h3><p>Pulsa Crear: cada idea se analiza antes de gastar en producción.</p><a class="btn primary" href="#/create">Nueva idea</a></div>`}
    </section>`,
  };
}
function bindIntel() {
  const ce = $("#chedit"); if (ce) ce.onclick = channelSheet;
  const we = $("#wedit"); if (we) we.onclick = weightsSheet;
  const yd = $("#ytdis"); if (yd) yd.onclick = async () => { if (!confirm("¿Desconectar YouTube Analytics?")) return; S.intelSet = await api("/api/youtube", { method: "DELETE" }); render(); };
}
function channelSheet() {
  const st = S.intelSet;
  openSheet("Tu canal", `<div class="seg" style="margin-bottom:14px" role="radiogroup"><button type="button" data-cm="nuevo" class="${st.channel_mode !== "consolidado" ? "on" : ""}">Canal nuevo</button><button type="button" data-cm="consolidado" class="${st.channel_mode === "consolidado" ? "on" : ""}">Audiencia consolidada</button></div>
    <p class="dim" style="font-size:12.5px;margin-top:0">Con un canal nuevo la previsión solo usa canales pequeños del nicho; nunca se extrapola desde grandes creadores.</p>
    <div class="grid g2" style="gap:10px">
      <div class="field"><label for="csubs">Suscriptores</label><input type="number" id="csubs" min="0" inputmode="numeric" value="${st.subscribers ?? ""}"></div>
      <div class="field"><label for="cid">ID del canal (opcional, UC…)</label><input type="text" id="cid" autocapitalize="off" value="${esc(st.channel_id || "")}"></div>
      <div class="field"><label for="clang">Idioma</label><select id="clang">${[["es", "Español"], ["en", "Inglés"], ["pt", "Portugués"]].map(([v, l]) => `<option value="${v}" ${st.language === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="field"><label for="creg">Región principal</label><input type="text" id="creg" maxlength="2" autocapitalize="characters" value="${esc(st.region)}"></div>
      <div class="field"><label for="cae">Presupuesto por análisis (€)</label><input type="number" id="cae" min="0.1" max="20" step="0.1" inputmode="decimal" value="${st.analysis_eur}"></div>
    </div>
    <label class="list-row" style="padding:0;margin:4px 0 14px;cursor:pointer"><span class="grow t">Canal monetizado (Programa de Partners)</span><span class="toggle"><input type="checkbox" id="cmon" ${st.monetized ? "checked" : ""}><span></span></span></label>
    <p class="dim" style="font-size:12.5px">Con el ID del canal, el análisis usa también las estadísticas públicas de tus últimos vídeos.</p>
    <button class="btn primary block" id="csave">Guardar</button>`,
  (sh) => {
    let mode = st.channel_mode;
    sh.querySelectorAll("[data-cm]").forEach((b) => (b.onclick = () => { mode = b.dataset.cm; sh.querySelectorAll("[data-cm]").forEach((x) => x.classList.toggle("on", x === b)); }));
    sh.querySelector("#csave").onclick = async () => {
      try { S.intelSet = await api("/api/intel/settings", { method: "PUT", body: { channel_mode: mode, subscribers: sh.querySelector("#csubs").value === "" ? null : +sh.querySelector("#csubs").value,
          channel_id: sh.querySelector("#cid").value, language: sh.querySelector("#clang").value, region: sh.querySelector("#creg").value,
          analysis_eur: +sh.querySelector("#cae").value, monetized: sh.querySelector("#cmon").checked } });
        toast("Canal guardado", "ok"); closeSheet(); render(); } catch (e) { toast(e.message, "err"); }
    };
  });
}
function weightsSheet() {
  const st = S.intelSet, w = st.weights;
  const lang = st.language in (st.rpm || {}) ? st.language : st.language;
  const rpm = (st.rpm || {})[lang] || st.rpm_defaults[lang] || st.rpm_defaults.default;
  openSheet("DerteScore y RPM", `<p class="muted" style="margin-top:0;font-size:13.5px">Pesos relativos (se normalizan a 100%). Cada uno lleva su justificación.</p>
    ${Object.keys(w).map((k) => `<div class="wrow"><label for="w-${k}"><b>${esc(st.weight_labels[k])}</b><small>${esc(st.weight_rationale[k])}</small></label>
      <input type="range" id="w-${k}" data-w="${k}" min="0" max="0.4" step="0.01" value="${w[k]}"><output>${Math.round(w[k] * 100)}</output></div>`).join("")}
    <h3 class="sh">RPM supuesto · ${esc(lang)} (USD por 1.000 visualizaciones)</h3>
    <p class="dim" style="font-size:12.5px;margin-top:0">Supuestos editables, no datos. Ajústalos con los ingresos reales de tu canal.</p>
    <div class="grid g3" style="gap:10px">${["low", "mid", "high"].map((k) => `<div class="field"><label for="r-${k}">${{ low: "Bajo", mid: "Medio", high: "Alto" }[k]}</label><input type="number" id="r-${k}" min="0" max="100" step="0.1" inputmode="decimal" value="${rpm[k]}"></div>`).join("")}</div>
    <button class="btn primary block" id="wsave">Guardar</button>`,
  (sh) => {
    sh.querySelectorAll("[data-w]").forEach((r) => (r.oninput = () => (r.nextElementSibling.textContent = Math.round(r.value * 100))));
    sh.querySelector("#wsave").onclick = async () => {
      const weights = {}; sh.querySelectorAll("[data-w]").forEach((r) => (weights[r.dataset.w] = +r.value));
      const rp = { ...(st.rpm || {}), [lang]: { low: +sh.querySelector("#r-low").value, mid: +sh.querySelector("#r-mid").value, high: +sh.querySelector("#r-high").value } };
      try { S.intelSet = await api("/api/intel/settings", { method: "PUT", body: { weights, rpm: rp } }); toast("Guardado", "ok"); closeSheet(); render(); } catch (e) { toast(e.message, "err"); }
    };
  });
}
