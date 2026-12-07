/* IronWallet HUD — vanilla JS, no build step. */
"use strict";

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
/* money: everything is shown in the base currency (CHF → Swiss format, EUR → Italian format) */
const fmtCache = {};
function moneyFmt(cur, digits) {
  const key = `${cur}|${digits}`;
  const f = fmtCache[key] ||= new Intl.NumberFormat(cur === "EUR" ? "it-IT" : "it-CH",
    { style: "currency", currency: cur, minimumFractionDigits: digits, maximumFractionDigits: digits });
  return { format: (v) => (v < 0 && Math.abs(v) >= 0.5 * 10 ** -digits ? "−" : "") + f.format(Math.abs(v)) };  // "−CHF 86.40", not "CHF-86.40"
}
const BASE = () => state.base || "CHF";
const fmt = { format: (v) => moneyFmt(BASE(), 2).format(v) };
const fmt0 = { format: (v) => moneyFmt(BASE(), 0).format(v) };
const eur = (v, cur) => moneyFmt(cur || BASE(), 2).format(v);
/* base amount, plus the original one when the transaction was in another currency */
const dual = (x) => x.original_currency && x.original_currency !== (x.currency || BASE())
  ? `${eur(x.original_amount, x.original_currency)}<small class="conv"> ≈ ${eur(x.amount)}</small>` : eur(x.amount);
const MONTHS = ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"];
const monthLabel = (m) => `${MONTHS[+m.slice(5, 7) - 1]} ${m.slice(2, 4)}`;
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const SVG = "http://www.w3.org/2000/svg";

const state = { overview: null, categories: [], view: "dashboard", voice: false, title: "Signore" };

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {},
    ...opts,
    body: opts.body && !(opts.body instanceof FormData) ? JSON.stringify(opts.body) : opts.body,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Errore ${res.status}`);
  return data;
}

function toast(msg, ms = 3200) {
  const t = $("#toast");
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), ms);
}

/* ---------------- tooltip ---------------- */
const tip = $("#tooltip");
function showTip(evt, title, rows) {
  tip.innerHTML = `<div class="tt-title">${esc(title)}</div>` + rows.map(([k, v, color]) =>
    `<div class="tt-row"><span>${color ? `<i class="key" style="background:${color};margin:0"></i>` : ""}${esc(k)}</span><span>${esc(v)}</span></div>`).join("");
  tip.hidden = false;
  const pad = 14, w = tip.offsetWidth, h = tip.offsetHeight;
  let x = evt.clientX + pad, y = evt.clientY + pad;
  if (x + w > innerWidth - 8) x = evt.clientX - w - pad;
  if (y + h > innerHeight - 8) y = evt.clientY - h - pad;
  tip.style.left = `${x}px`; tip.style.top = `${y}px`;
}
const hideTip = () => (tip.hidden = true);

function el(tag, attrs = {}, parent) {
  const n = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (parent) parent.appendChild(n);
  return n;
}
/* round axis: 4 ticks with a "nice" step (1, 2, 2.5, 5 × 10^n) */
function niceMax(v, ticks = 4) {
  if (v <= 0) return ticks;
  const raw = v / ticks, p = 10 ** Math.floor(Math.log10(raw)), n = raw / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p * ticks;
}
const compact = (v) => Math.abs(v) >= 1000 ? `${(v / 1000).toLocaleString("it-IT", { maximumFractionDigits: 1 })}k` : `${Math.round(v)}`;

/* bar end rounded only at the data end (top), anchored square on the baseline */
function barPath(x, y, w, h, r = 4) {
  r = Math.min(r, w / 2, h);
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

/* ---------------- charts ---------------- */
function chartCashflow(container, flows) {
  container.innerHTML = "";
  const W = container.clientWidth || 600, H = 230, m = { t: 12, r: 8, b: 26, l: 44 };
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Entrate e uscite per mese" }, container);
  const max = niceMax(Math.max(...flows.flatMap((f) => [f.income, f.expenses]), 1));
  const iw = W - m.l - m.r, ih = H - m.t - m.b, y = (v) => m.t + ih - (v / max) * ih;
  for (let i = 0; i <= 4; i++) {
    const v = (max / 4) * i;
    el("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), class: i ? "grid" : "axis" }, svg);
    el("text", { x: m.l - 6, y: y(v) + 4, "text-anchor": "end" }, svg).textContent = compact(v);
  }
  const band = iw / flows.length, bw = Math.min(26, (band - 18) / 2), gap = 2;
  flows.forEach((f, i) => {
    const cx = m.l + band * i + band / 2;
    [[f.income, css("--s-income"), cx - bw - gap / 2], [f.expenses, css("--s-expense"), cx + gap / 2]].forEach(([v, c, x]) => {
      const h = (v / max) * ih;
      if (h > 0) el("path", { d: barPath(x, y(v), bw, h), fill: c }, svg);
    });
    el("text", { x: cx, y: H - 8, "text-anchor": "middle" }, svg).textContent = monthLabel(f.month);
    const hit = el("rect", { x: m.l + band * i, y: m.t, width: band, height: ih, class: "hit" }, svg);
    hit.addEventListener("mousemove", (e) => showTip(e, monthLabel(f.month), [
      ["Entrate", eur(f.income), css("--s-income")], ["Uscite", eur(f.expenses), css("--s-expense")],
      ["Investito", eur(f.invested)], ["Netto", eur(f.net)],
      ["Risparmio", f.savings_rate == null ? "—" : `${f.savings_rate}%`]]));
    hit.addEventListener("mouseleave", hideTip);
  });
}

function chartCategories(container, cats) {
  container.innerHTML = "";
  const rows = cats.filter((c) => c.bucket !== "savings").slice(0, 8);
  if (!rows.length) { container.innerHTML = `<div class="empty-msg">Nessuna uscita questo mese.</div>`; return; }
  const W = container.clientWidth || 400, rh = 26, H = rows.length * rh + 4, labelW = 130, valW = 78;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Uscite per categoria" }, container);
  const max = Math.max(...rows.map((r) => r.total)), iw = W - labelW - valW;
  const total = rows.reduce((a, r) => a + r.total, 0);
  rows.forEach((r, i) => {
    const yy = i * rh + 4, w = Math.max(2, (r.total / max) * iw);
    el("text", { x: 0, y: yy + 13 }, svg).textContent = r.category.length > 18 ? r.category.slice(0, 17) + "…" : r.category;
    el("path", { d: `M${labelW},${yy + 4}H${labelW + w - 4}Q${labelW + w},${yy + 4} ${labelW + w},${yy + 8}V${yy + 14}Q${labelW + w},${yy + 18} ${labelW + w - 4},${yy + 18}H${labelW}Z`, fill: css("--s-income") }, svg);
    el("text", { x: W, y: yy + 13, "text-anchor": "end" }, svg).textContent = fmt0.format(r.total);
    const hit = el("rect", { x: 0, y: yy, width: W, height: rh, class: "hit" }, svg);
    hit.addEventListener("mousemove", (e) => showTip(e, r.category, [["Totale", eur(r.total)], ["Movimenti", r.count], ["Quota", `${Math.round((100 * r.total) / total)}%`]]));
    hit.addEventListener("mouseleave", hideTip);
    hit.addEventListener("click", () => { goto("transactions"); $("#f-category").value = r.category; loadTransactions(); });
  });
}

const PAC_COLORS = { prudente: "--s-income", bilanciato: "--s-expense", dinamico: "--s-3" };
function chartPac(container, scen) {
  container.innerHTML = "";
  const names = Object.keys(scen), first = scen[names[0]];
  const W = container.clientWidth || 500, H = 240, m = { t: 12, r: 92, b: 24, l: 50 };
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Proiezione PAC" }, container);
  const max = niceMax(Math.max(...names.map((n) => scen[n].final_value)));
  const years = first.years, iw = W - m.l - m.r, ih = H - m.t - m.b;
  const x = (yr) => m.l + (yr / years) * iw, y = (v) => m.t + ih - (v / max) * ih;
  for (let i = 0; i <= 4; i++) {
    const v = (max / 4) * i;
    el("line", { x1: m.l, x2: m.l + iw, y1: y(v), y2: y(v), class: i ? "grid" : "axis" }, svg);
    el("text", { x: m.l - 6, y: y(v) + 4, "text-anchor": "end" }, svg).textContent = compact(v);
  }
  const step = Math.max(1, Math.ceil(years / 6));
  for (let yr = 0; yr <= years; yr += step) el("text", { x: x(yr), y: H - 6, "text-anchor": "middle" }, svg).textContent = `${yr}a`;
  const line = (pts) => pts.map((p, i) => `${i ? "L" : "M"}${x(p.year)},${y(p.v)}`).join("");
  el("path", { d: line(first.series.map((s) => ({ year: s.year, v: s.contributed }))), fill: "none", stroke: css("--s-neutral"), "stroke-width": 2, "stroke-dasharray": "5 4" }, svg);
  const labels = [];
  names.forEach((n) => {
    const s = scen[n];
    el("path", { d: line(s.series.map((p) => ({ year: p.year, v: p.value }))), fill: "none", stroke: css(PAC_COLORS[n]), "stroke-width": 2, "stroke-linejoin": "round" }, svg);
    labels.push({ n, y: y(s.final_value) });
  });
  labels.sort((a, b) => a.y - b.y);
  labels.forEach((l, i) => { if (i && l.y - labels[i - 1].y < 13) l.y = labels[i - 1].y + 13; });
  labels.forEach((l) => { el("text", { x: m.l + iw + 6, y: l.y + 4 }, svg).textContent = l.n; });
  el("text", { x: m.l + iw + 6, y: y(first.contributed) + 4 }, svg).textContent = "versato";
  const cross = el("line", { y1: m.t, y2: m.t + ih, class: "axis", visibility: "hidden" }, svg);
  const hit = el("rect", { x: m.l, y: m.t, width: iw, height: ih, class: "hit" }, svg);
  hit.addEventListener("mousemove", (e) => {
    const r = hit.getBoundingClientRect(), yr = Math.round(((e.clientX - r.left) / r.width) * years);
    cross.setAttribute("x1", x(yr)); cross.setAttribute("x2", x(yr)); cross.setAttribute("visibility", "visible");
    showTip(e, `Anno ${yr}`, [...names.map((n) => [n, fmt0.format(scen[n].series[yr].value), css(PAC_COLORS[n])]),
      ["versato", fmt0.format(first.series[yr].contributed), css("--s-neutral")]]);
  });
  hit.addEventListener("mouseleave", () => { hideTip(); cross.setAttribute("visibility", "hidden"); });
}

/* ---------------- render: dashboard ---------------- */
const SEV_ICON = { 3: "▲", 2: "◆", 1: "●" };
function threatItem(f, big = false) {
  const li = document.createElement("li");
  li.className = `threat sev-${f.severity}${f.review ? " reviewed" : ""}`;
  li.innerHTML = `
    <span class="sev">${SEV_ICON[f.severity]} ${esc(f.severity_label)}</span>
    <span class="t-title">${esc(f.title)}</span>
    <span class="t-amount">${dual(f)}</span>
    <span class="t-meta">${esc(f.date)} · ${esc(f.counterparty)} · ${esc(f.category || "")}</span>
    <span class="t-detail">${esc(f.detail)}</span>
    <span class="t-actions">${f.review ? `<span class="tag ${f.review}">${f.review === "ok" ? "✓ legittima" : "✕ non riconosciuta"}</span>
      <button class="btn small" data-act="clear">Annulla</button>` :
      `<button class="btn small" data-act="ok">✓ È legittima</button><button class="btn small danger" data-act="fraud">✕ Non la riconosco</button>`}</span>`;
  if (big) li.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/anomalies/${encodeURIComponent(f.tx_id)}/${f.kinds[0]}`, { method: "POST", body: { status: b.dataset.act } });
    if (b.dataset.act === "fraud") {
      jarvisSay(`Segnalazione registrata, ${state.title}. Le consiglio di bloccare subito la carta dall'app della banca e di aprire una contestazione per ${eur(-f.original_amount, f.original_currency)} verso ${f.counterparty}.`);
    }
    loadThreats(); loadOverview();
  }));
  else li.addEventListener("click", () => goto("threats"));
  return li;
}

function renderOverview(o) {
  state.overview = o;
  state.title = o.user_title || state.title;
  if (o.base_currency && o.base_currency !== state.base) {
    state.base = o.base_currency;
    $$(".cur").forEach((n) => (n.textContent = state.base));
  }
  $("#version").textContent = `v${o.version}`;
  const empty = o.transaction_count === 0;
  $("#empty-state").hidden = !empty; $("#dash").hidden = empty;
  const badge = $("#threat-badge");
  badge.hidden = !o.alerts.high; badge.textContent = o.alerts.high;
  if (empty) return;

  const m = o.month, avg = o.averages;
  $("#kpi-balance").textContent = fmt0.format(o.balance);
  $("#kpi-income").textContent = eur(m.income);
  $("#kpi-income-sub").textContent = avg.months ? `media ${fmt0.format(avg.income)}/mese` : "";
  $("#kpi-expenses").textContent = eur(m.expenses);
  $("#kpi-expenses-sub").textContent = avg.months ? `media ${fmt0.format(avg.expenses)}/mese` : "";
  $("#kpi-forecast").textContent = eur(o.forecast.projected);
  const delta = o.forecast.projected - avg.expenses;
  $("#kpi-forecast-sub").textContent = avg.months ? `${delta > 0 ? "▲" : "▼"} ${fmt0.format(Math.abs(delta))} rispetto alla media` : "";
  $("#kpi-invested").textContent = eur(m.invested);
  $("#kpi-invested-sub").textContent = avg.months ? `media ${fmt0.format(avg.invested)}/mese` : "";

  // reactor ring = average savings rate (target 20%+, full ring at 40%)
  const rate = avg.income ? (100 * avg.net) / avg.income : 0;
  const ring = Math.max(0, Math.min(1, rate / 40));
  $("#rx-progress").style.strokeDashoffset = 678.6 * (1 - ring);
  $("#kpi-savings").textContent = `Tasso di risparmio medio ${rate.toFixed(0)}%`;
  $("#reactor-caption").textContent = rate >= 20 ? "Riserve energetiche ottimali." : rate >= 10 ? "Riserve stabili: margine di miglioramento." : "Attenzione: risparmio sotto il 10%.";

  chartCashflow($("#chart-cashflow"), o.cashflow);
  chartCategories($("#chart-categories"), o.categories);
  $("#cat-title").textContent = `Uscite per categoria · ${o.categories_month === o.month.month ? "mese corrente" : monthLabel(o.categories_month)}`;

  $("#recurring-total").textContent = `${o.recurring.count} attivi · ${fmt0.format(o.recurring.monthly_cost)}/mese`;
  const b = $("#dash-budgets");
  b.innerHTML = o.budgets.length ? "" : `<div class="empty-msg">Nessun budget impostato. <button class="link" data-goto="budget">Crea budget →</button></div>`;
  o.budgets.slice(0, 5).forEach((x) => b.appendChild(budgetBar(x)));
  bindGoto(b);
}

function budgetBar(x) {
  const cls = x.status === "superato" ? "crit" : x.status === "a rischio" ? "warn" : "ok";
  const icon = { ok: "✓", warn: "⚠", crit: "✕" }[cls];
  const d = document.createElement("div");
  d.className = "bar-row";
  d.innerHTML = `<div class="bar-head"><span>${esc(x.category)}</span>
    <span><span class="num">${fmt0.format(x.spent)} / ${fmt0.format(x.limit)}</span> <span class="status ${cls}">${icon} ${esc(x.status)}</span></span></div>
    <div class="bar-track"><div class="bar-fill ${cls}" style="width:${Math.min(100, x.pct)}%"></div></div>`;
  return d;
}

async function loadOverview() {
  const o = await api("/api/overview");
  renderOverview(o);
  if (o.transaction_count) {
    const [threats, rec] = await Promise.all([api("/api/anomalies"), api("/api/recurring")]);
    const ul = $("#dash-threats"); ul.innerHTML = "";
    threats.slice(0, 5).forEach((f) => ul.appendChild(threatItem(f)));
    if (!threats.length) ul.innerHTML = `<li class="empty-msg">Nessuna minaccia rilevata. Perimetro sicuro.</li>`;
    const rl = $("#dash-recurring"); rl.innerHTML = "";
    rec.filter((r) => r.active).slice(0, 7).forEach((r) => {
      const li = document.createElement("li");
      li.innerHTML = `<span class="l-main"><span>${esc(r.label)}</span><span class="l-sub">${esc(r.period)} · prossimo ${esc(r.next_expected)}</span></span>
        <span class="num">${eur(r.last_amount)} ${r.price_change_pct >= 5 ? `<span class="up">▲${r.price_change_pct.toFixed(0)}%</span>` : ""}</span>`;
      rl.appendChild(li);
    });
  }
  renderConnections(o);
  return o;
}

/* ---------------- transactions ---------------- */
async function loadTransactions() {
  const p = new URLSearchParams();
  if ($("#f-month").value) p.set("month", $("#f-month").value);
  if ($("#f-category").value) p.set("category", $("#f-category").value);
  if ($("#f-search").value.trim()) p.set("q", $("#f-search").value.trim());
  const rows = await api(`/api/transactions?${p}`);
  const tb = $("#tx-table tbody"); tb.innerHTML = "";
  let inc = 0, out = 0;
  rows.forEach((t) => {
    t.amount > 0 ? (inc += t.amount) : (out += t.amount);
    const tr = document.createElement("tr");
    tr.innerHTML = `<td class="num">${esc(t.date)}</td>
      <td><div class="tx-desc"><span>${esc(t.counterparty || t.description)}</span><small>${esc(t.counterparty ? t.description : "")}${t.pending ? " · in attesa" : ""}</small></div></td>
      <td><select aria-label="Categoria">${state.categories.map((c) => `<option${c === t.category ? " selected" : ""}>${esc(c)}</option>`).join("")}</select></td>
      <td class="num ${t.amount > 0 ? "pos" : ""}">${dual(t)}</td>`;
    tr.querySelector("select").addEventListener("change", async (e) => {
      await api(`/api/transactions/${encodeURIComponent(t.id)}`, { method: "PATCH", body: { category: e.target.value } });
      toast("Categoria aggiornata e bloccata per le prossime sincronizzazioni");
    });
    tb.appendChild(tr);
  });
  $("#tx-summary").textContent = `${rows.length} movimenti · entrate ${eur(inc)} · uscite ${eur(-out)}`;
}

/* ---------------- threats ---------------- */
async function loadThreats() {
  const list = await api(`/api/anomalies?include_reviewed=${$("#show-reviewed").checked}`);
  const ul = $("#threats-list"); ul.innerHTML = "";
  list.forEach((f) => ul.appendChild(threatItem(f, true)));
  if (!list.length) ul.innerHTML = `<li class="empty-msg">Nessuna uscita dubbia. Perimetro sicuro.</li>`;
}

/* ---------------- budget ---------------- */
let suggestion = null;
async function loadBudget(useSuggestion = false) {
  const [b, s] = await Promise.all([api("/api/budgets"), suggestion ? Promise.resolve(suggestion) : api("/api/budgets/suggest")]);
  suggestion = s;
  const statusBy = Object.fromEntries(b.status.map((x) => [x.category, x]));
  const cats = state.categories.filter((c) => !["Stipendio", "Entrate varie", "Trasferimenti", "Investimenti"].includes(c));
  cats.sort((a, c) => (s.history[c] || 0) - (s.history[a] || 0));
  const tb = $("#budget-table tbody"); tb.innerHTML = "";
  cats.forEach((c) => {
    const val = useSuggestion ? s.budgets[c] ?? "" : b.limits[c] ?? "";
    const st = statusBy[c];
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${esc(c)}</td><td class="num">${s.history[c] ? fmt0.format(s.history[c]) : "—"}</td>
      <td class="num"><input type="number" min="0" step="5" data-cat="${esc(c)}" value="${val}"></td><td></td>`;
    if (st) tr.lastElementChild.appendChild(budgetBar(st));
    tb.appendChild(tr);
  });
  const rb = $("#rule-bars"); rb.innerHTML = "";
  [["Necessità", "needs", 50], ["Desideri", "wants", 30], ["Risparmio", "savings", 20]].forEach(([label, k, pct]) => {
    const cur = s.current[k], target = s.rule[k];
    const curPct = s.income ? (100 * cur) / s.income : 0;
    const good = k === "savings" ? cur >= target : cur <= target;
    const d = document.createElement("div"); d.className = "bar-row";
    d.innerHTML = `<div class="bar-head"><span>${label} · obiettivo ${pct}%</span><span><span class="num">${fmt0.format(cur)} (${curPct.toFixed(0)}%)</span>
      <span class="status ${good ? "ok" : "warn"}">${good ? "✓ ok" : "⚠ da rivedere"}</span></span></div>
      <div class="bar-track"><div class="bar-fill ${good ? "ok" : "warn"}" style="width:${Math.min(100, curPct)}%"></div></div>`;
    rb.appendChild(d);
  });
  const note = document.createElement("p"); note.className = "muted";
  note.textContent = `Entrate medie: ${fmt0.format(s.income)}/mese. ` + (s.wants_scale < 1
    ? `Per arrivare al 20% di risparmio la proposta riduce le spese per desideri al ${Math.round(s.wants_scale * 100)}% dell'attuale.`
    : "Le tue spese per desideri sono già compatibili con un risparmio del 20%.");
  rb.appendChild(note);
}

/* ---------------- goals & PAC ---------------- */
async function loadGoals() {
  const p = await api("/api/goals");
  $("#goals-surplus").textContent = `Surplus medio ${fmt0.format(p.monthly_surplus)}/mese · allocabili ${fmt0.format(p.available)} · liberi ${fmt0.format(p.unallocated)}`;
  const box = $("#goals-list"); box.innerHTML = "";
  if (!p.goals.length) box.innerHTML = `<div class="empty-msg">Nessun obiettivo. Suggerimento: inizia da un fondo di emergenza tra ${fmt0.format(p.emergency_fund.min)} e ${fmt0.format(p.emergency_fund.target)} (3–6 mesi di spese).</div>`;
  p.goals.forEach((g) => {
    const d = document.createElement("div"); d.className = "goal";
    const cls = g.feasible ? "ok" : "warn";
    d.innerHTML = `<div class="goal-head"><span class="goal-name">${esc(g.name)} <span class="tag">${g.kind === "investment" ? "investimento" : "risparmio"} · P${g.priority}</span></span>
      <span class="status ${cls}">${g.feasible ? "✓ in linea" : "⚠ non in linea"}</span></div>
      <div class="bar-row"><div class="bar-head"><span class="num">${fmt0.format(g.saved)} / ${fmt0.format(g.target)}</span><span>${g.progress_pct}%</span></div>
      <div class="bar-track"><div class="bar-fill" style="width:${g.progress_pct}%"></div></div></div>
      <div class="goal-meta"><span>Assegnati: <b>${fmt0.format(g.allocated_monthly)}/mese</b></span>
      ${g.required_monthly != null ? `<span>Necessari: ${fmt0.format(g.required_monthly)}/mese</span>` : ""}
      ${g.deadline ? `<span>Scadenza: ${esc(g.deadline)}</span>` : ""}${g.eta ? `<span>Stima: ${esc(g.eta.slice(0, 7))}</span>` : ""}</div>
      <div class="row-gap" style="margin-top:8px"><label style="flex-direction:row;align-items:center">Aggiorna accantonato (${BASE()}) <input type="number" min="0" step="1" value="${g.saved}" style="width:110px"></label>
      <button class="btn small" data-act="save">Salva</button><button class="btn small danger" data-act="del">Elimina</button></div>`;
    d.querySelector("[data-act=save]").addEventListener("click", async () => {
      await api(`/api/goals/${g.id}`, { method: "PATCH", body: { saved: +d.querySelector("input").value } }); loadGoals();
    });
    d.querySelector("[data-act=del]").addEventListener("click", async () => {
      if (confirm(`Eliminare l'obiettivo "${g.name}"?`)) { await api(`/api/goals/${g.id}`, { method: "DELETE" }); loadGoals(); }
    });
    box.appendChild(d);
  });
  if (!loadGoals._pacInit && p.unallocated > 0) { $("#pac-monthly").value = Math.max(50, Math.round(p.unallocated / 50) * 50); loadGoals._pacInit = true; }
  loadPac();
}

async function loadPac() {
  const q = new URLSearchParams({ monthly: +$("#pac-monthly").value || 0, years: Math.max(1, Math.min(60, +$("#pac-years").value || 10)), initial: +$("#pac-initial").value || 0 });
  const sc = await api(`/api/invest/projection?${q}`);
  $("#pac-legend").innerHTML = Object.keys(sc).map((n) => `<span><i class="key-line" style="border-color:${css(PAC_COLORS[n])}"></i> ${n} ${sc[n].annual_return}%</span>`).join("") +
    `<span><i class="key-line" style="border-color:${css("--s-neutral")};border-top-style:dashed"></i> versato</span>`;
  chartPac($("#chart-pac"), sc);
  $("#pac-cards").innerHTML = Object.entries(sc).map(([n, s]) => `<div class="pac-card"><div class="label"><i class="key" style="background:${css(PAC_COLORS[n])};margin:0"></i>${n} · ${s.annual_return}%</div>
    <div class="value">${fmt0.format(s.final_value)}</div><div class="sub">guadagno ${fmt0.format(s.gain)} · reale ${fmt0.format(s.final_real)}</div></div>`).join("");
}

/* ---------------- connections ---------------- */
function renderConnections(o) {
  const ul = $("#connections-list"); ul.innerHTML = "";
  if (!o.connections.length) ul.innerHTML = `<li class="empty-msg">Nessuna fonte collegata.</li>`;
  o.connections.forEach((c) => {
    const accs = o.accounts.filter((a) => a.connection_id === c.id);
    const li = document.createElement("li");
    const st = c.last_error ? `<span class="status crit">✕ errore</span>` : c.status === "pending" ? `<span class="status warn">⚠ consenso in attesa</span>` : `<span class="status ok">✓ ${c.status === "manual" ? "import manuale" : "attiva"}</span>`;
    li.innerHTML = `<span class="l-main"><span>${esc(c.label)}</span><span class="l-sub">${accs.map((a) => `${esc(a.name)}: ${a.balance != null ? eur(a.balance, a.currency) : "saldo n/d"}`).join(" · ") || "nessun conto"}
      ${c.last_sync ? ` · sync ${esc(c.last_sync.replace("T", " ").slice(0, 16))}` : ""}${c.last_error ? `<br>${esc(c.last_error)}` : ""}</span></span>
      <span class="row-gap">${st}<button class="btn small danger">Rimuovi</button></span>`;
    li.querySelector("button").addEventListener("click", async () => {
      if (!confirm(`Rimuovere "${c.label}" e tutti i suoi movimenti da IronWallet?`)) return;
      await api(`/api/connections/${encodeURIComponent(c.id)}`, { method: "DELETE" }); refreshAll();
    });
    ul.appendChild(li);
  });
  if (o.fx) {
    const li = document.createElement("li");
    li.innerHTML = `<span class="l-main"><span>Tassi di cambio → ${esc(o.fx.base)}</span><span class="l-sub">${o.fx.source === "BCE"
      ? `BCE, aggiornati ${esc((o.fx.updated_at || "").replace("T", " ").slice(0, 16))}` : "valori approssimativi: premi Aggiorna (serve internet)"}</span></span>
      <button class="btn small">Aggiorna</button>`;
    li.querySelector("button").addEventListener("click", async () => {
      const r = await api("/api/fx/refresh", { method: "POST" });
      toast(r.ok ? "Tassi aggiornati dalla BCE" : `Aggiornamento non riuscito: ${r.error}`); refreshAll();
    });
    ul.appendChild(li);
  }
  if (!o.gocardless_configured) {
    $("#gc-hint").innerHTML = `Per collegare le banche in automatico crea un account gratuito su <b>GoCardless Bank Account Data</b>,
      genera le chiavi in <i>User secrets</i> e inseriscile nel file <code>.env</code> (GOCARDLESS_SECRET_ID / GOCARDLESS_SECRET_KEY), poi riavvia IronWallet.
      Copre solo banche UE/UK (non PostFinance). Nel frattempo puoi usare l'import di CSV e camt.053.`;
    $("#gc-box").hidden = true;
  }
}

let banks = null;
async function loadBanks() {
  if (!state.overview?.gocardless_configured) return;
  try { banks = banks || await api("/api/connectors/gocardless/institutions?country=IT"); }
  catch (e) { $("#gc-banks").innerHTML = `<li class="empty-msg">${esc(e.message)}</li>`; return; }
  const q = $("#gc-search").value.toLowerCase();
  const ul = $("#gc-banks"); ul.innerHTML = "";
  banks.filter((b) => b.name.toLowerCase().includes(q)).slice(0, 60).forEach((b) => {
    const li = document.createElement("li");
    li.innerHTML = `<span class="row-gap">${b.logo ? `<img src="${esc(b.logo)}" alt="">` : ""}${esc(b.name)}</span><span class="muted">${b.max_days} gg storico</span>`;
    li.addEventListener("click", async () => {
      try {
        const r = await api("/api/connectors/gocardless/link", { method: "POST", body: { institution_id: b.id, institution_name: b.name } });
        jarvisSay(`Ti reindirizzo a ${b.name} per autorizzare l'accesso in sola lettura.`);
        setTimeout(() => (location.href = r.link), 900);
      } catch (e) { toast(e.message); }
    });
    ul.appendChild(li);
  });
}

/* ---------------- J.A.R.V.I.S. ---------------- */
const log = $("#jarvis-log");
function addMsg(text, who) {
  const d = document.createElement("div"); d.className = `msg ${who}`; log.appendChild(d);
  if (who === "bot" && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    let i = 0; const step = Math.max(1, Math.round(text.length / 120));
    const t = setInterval(() => { i += step; d.textContent = text.slice(0, i); log.scrollTop = log.scrollHeight; if (i >= text.length) clearInterval(t); }, 12);
  } else d.textContent = text;
  log.scrollTop = log.scrollHeight;
}
function speak(text) {
  if (!state.voice || !("speechSynthesis" in window)) return;
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text.replace(/[•✓⚠✕▲◆●→]/g, "").replace(/€/g, " euro")
    .replace(/(\d)'(\d)/g, "$1$2").replace(/\bCHF\b/g, "franchi"));
  u.lang = "it-IT"; u.rate = 1.04; u.pitch = 0.9;
  const v = speechSynthesis.getVoices().find((x) => x.lang.startsWith("it") && /male|diego|luca|cosimo/i.test(x.name)) || speechSynthesis.getVoices().find((x) => x.lang.startsWith("it"));
  if (v) u.voice = v;
  speechSynthesis.speak(u);
}
function jarvisSay(text) { addMsg(text, "bot"); speak(text); }

async function ask(message) {
  if (!message.trim()) return;
  addMsg(message, "user");
  const j = $("#jarvis"); j.classList.add("thinking"); $("#j-state").textContent = "elaborazione…";
  try {
    const r = await api("/api/assistant", { method: "POST", body: { message } });
    jarvisSay(r.reply);
    const views = { anomalies: "threats", budget: "budget", goals: "goals", invest: "goals", transactions: "transactions" };
    if (r.action === "refresh") refreshAll();
    if (r.action === "invest" && r.data) { $("#pac-monthly").value = r.data.monthly; $("#pac-years").value = r.data.years; }
    if (r.action === "transactions" && r.data) {
      $("#f-category").value = r.data.category || "";
      $("#f-month").value = r.data.end && r.data.start.slice(0, 7) === shiftMonth(r.data.end, -1) ? r.data.start.slice(0, 7) : "";
    }
    if (views[r.action]) goto(views[r.action]);
  } catch (e) { jarvisSay(`Errore di sistema: ${e.message}`); }
  finally { j.classList.remove("thinking"); $("#j-state").textContent = "online"; }
}
const shiftMonth = (iso, d) => { const [y, m] = iso.slice(0, 7).split("-").map(Number); const t = new Date(y, m - 1 + d, 1); return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}`; };

function setupVoice() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const mic = $("#btn-mic");
  if (!SR) { mic.disabled = true; mic.title = "Riconoscimento vocale non supportato da questo browser"; }
  else {
    const rec = new SR(); rec.lang = "it-IT"; rec.interimResults = false;
    rec.onresult = (e) => ask(e.results[0][0].transcript);
    rec.onend = () => { $("#jarvis").classList.remove("listening"); $("#j-state").textContent = "online"; };
    mic.addEventListener("click", () => { $("#jarvis").classList.add("listening"); $("#j-state").textContent = "in ascolto…"; rec.start(); });
  }
  const vb = $("#btn-voice");
  state.voice = localStorage.getItem("iw-voice") === "1";
  const sync = () => { vb.setAttribute("aria-pressed", state.voice); vb.textContent = state.voice ? "🔊" : "🔈"; };
  sync();
  vb.addEventListener("click", () => { state.voice = !state.voice; localStorage.setItem("iw-voice", state.voice ? "1" : "0"); sync(); if (!state.voice) speechSynthesis?.cancel(); });
}

/* ---------------- navigation ---------------- */
const loaders = { transactions: loadTransactions, threats: loadThreats, budget: () => loadBudget(), goals: loadGoals, connections: loadBanks, dashboard: loadOverview };
function goto(view) {
  state.view = view;
  $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.view === view));
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${view}`));
  loaders[view]?.().catch((e) => toast(e.message));
}
function bindGoto(root = document) { $$("[data-goto]", root).forEach((b) => (b.onclick = (e) => { e.stopPropagation(); goto(b.dataset.goto); })); }
async function refreshAll() { suggestion = null; await loadOverview(); if (state.view !== "dashboard") loaders[state.view]?.(); }

async function runSync(btn) {
  btn.disabled = true; $("#j-state").textContent = "scansione…";
  try {
    const r = await api("/api/sync", { method: "POST" });
    const n = r.reduce((a, x) => a + (x.new_transactions || 0), 0), errs = r.filter((x) => !x.ok);
    jarvisSay(r.length ? `Scansione completata: ${n} nuovi movimenti.${errs.length ? ` ${errs.length} fonti in errore.` : ""}` : "Nessuna fonte da sincronizzare.");
    await refreshAll();
  } catch (e) { toast(e.message); }
  finally { btn.disabled = false; $("#j-state").textContent = "online"; }
}

async function loadDemo() {
  await api("/api/demo", { method: "POST" });
  await refreshAll();
  jarvisSay(`Simulazione attivata, ${state.title}. Ho individuato alcune uscite sospette: le trova nel pannello Minacce.`);
}

/* ---------------- boot ---------------- */
function clock() {
  const d = new Date();
  $("#clock-time").textContent = d.toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  $("#clock-date").textContent = d.toLocaleDateString("it-IT", { weekday: "short", day: "2-digit", month: "short", year: "numeric" });
}

async function boot() {
  const lines = ["> Inizializzazione IronWallet…", "> Collegamento database locale… OK", "> Caricamento moduli di analisi… OK",
    "> Protocollo rilevamento minacce… ATTIVO", "> J.A.R.V.I.S. online."];
  const bl = $("#boot-log"), fast = matchMedia("(prefers-reduced-motion: reduce)").matches || sessionStorage.getItem("iw-booted");
  for (const l of lines) { bl.textContent += l + "\n"; if (!fast) await new Promise((r) => setTimeout(r, 260)); }
  sessionStorage.setItem("iw-booted", "1");
  $("#boot").classList.add("done");
}

document.addEventListener("DOMContentLoaded", async () => {
  clock(); setInterval(clock, 1000);
  $$(".tab").forEach((t) => t.addEventListener("click", () => goto(t.dataset.view)));
  bindGoto();
  $("#btn-sync").addEventListener("click", (e) => runSync(e.currentTarget));
  $("#btn-demo").addEventListener("click", loadDemo);
  $("#btn-demo-2").addEventListener("click", loadDemo);
  ["#f-month", "#f-category"].forEach((s) => $(s).addEventListener("change", loadTransactions));
  let deb; $("#f-search").addEventListener("input", () => { clearTimeout(deb); deb = setTimeout(loadTransactions, 250); });
  $("#show-reviewed").addEventListener("change", loadThreats);
  $("#btn-suggest").addEventListener("click", () => { loadBudget(true); toast("Proposta caricata: rivedila e premi Salva"); });
  $("#btn-save-budgets").addEventListener("click", async () => {
    const body = Object.fromEntries($$("#budget-table input").map((i) => [i.dataset.cat, i.value === "" ? null : +i.value]));
    await api("/api/budgets", { method: "PUT", body }); toast("Budget salvati"); loadBudget(); loadOverview();
  });
  $("#goal-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.target));
    const body = { name: f.name, kind: f.kind, target: +f.target, saved: +f.saved || 0, priority: +f.priority, expected_return: +f.expected_return || 0 };
    if (f.deadline) body.deadline = f.deadline;
    try { await api("/api/goals", { method: "POST", body }); e.target.reset(); loadGoals(); } catch (err) { toast(err.message); }
  });
  let pacDeb; ["#pac-monthly", "#pac-years", "#pac-initial"].forEach((s) => $(s).addEventListener("input", () => { clearTimeout(pacDeb); pacDeb = setTimeout(loadPac, 200); }));
  $("#csv-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    if (!fd.get("institution")) fd.set("institution", "Import CSV");
    if (fd.get("balance") === "") fd.delete("balance");
    try {
      const r = await api("/api/import", { method: "POST", body: fd });
      jarvisSay(`Import completato: ${r.imported} movimenti letti, ${r.new} nuovi` +
        (r.currencies.length > 1 ? `, suddivisi in ${r.currencies.length} conti (${r.currencies.join(", ")}).` : ".") +
        (r.warnings?.length ? `\nAttenzione, alcuni controlli di coerenza non tornano:\n• ${r.warnings.join("\n• ")}` : ""));
      e.target.reset(); refreshAll();
    } catch (err) { toast(err.message, 6000); }
  });
  let bankDeb; $("#gc-search").addEventListener("input", () => { clearTimeout(bankDeb); bankDeb = setTimeout(loadBanks, 200); });
  $("#jarvis-form").addEventListener("submit", (e) => { e.preventDefault(); const i = $("#jarvis-text"); ask(i.value); i.value = ""; });
  $$(".jarvis-quick button").forEach((b) => b.addEventListener("click", () => ask(b.dataset.cmd)));
  $("#jarvis-toggle").addEventListener("click", () => { const j = $("#jarvis"); j.classList.toggle("open"); $("#jarvis-toggle").setAttribute("aria-expanded", j.classList.contains("open")); });
  setupVoice();
  let rs; addEventListener("resize", () => { clearTimeout(rs); rs = setTimeout(() => state.overview && state.view === "dashboard" && renderOverview(state.overview), 200); });

  const bootP = boot();
  try {
    state.categories = await api("/api/categories");
    $("#f-category").innerHTML += state.categories.map((c) => `<option>${esc(c)}</option>`).join("");
    const o = await loadOverview();
    await bootP;
    const link = new URLSearchParams(location.search).get("link");
    if (link) { history.replaceState(null, "", "/"); jarvisSay(link === "ok" ? "Banca collegata con successo. Movimenti sincronizzati." : "Il collegamento con la banca non è andato a buon fine. Riprova dalla sezione Connessioni."); }
    else if (o.transaction_count) ask("riepilogo");
    else jarvisSay(`Buongiorno, ${state.title}. Sono J.A.R.V.I.S. Non ho ancora accesso ai suoi conti: colleghi una banca, importi un CSV o scriva "carica demo".`);
  } catch (e) { await bootP; jarvisSay(`Errore di avvio: ${e.message}`); }
});
