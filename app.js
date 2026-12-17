"use strict";
// FDH Bet: site estático. Lê data/odds.json e data/bets.json; o bilhete vira uma mensagem de WhatsApp.

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (x, d = 2) => x.toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d });
const brl = (x) => "R$ " + num(x);

let ODDS = null, BETS = [], SEL = {}; // SEL: id -> {id, odd, label, desc, teams, groups, open}
const slip = JSON.parse(localStorage.getItem("fdh-slip") || '{"ids":[],"tipo":"S","apelido":"","valor":"","pin":""}');
const save = () => localStorage.setItem("fdh-slip", JSON.stringify(slip));

// ---------------------------------------------------------------- regras (iguais às de fdh/model.py)
function maxStake(odd) {
  for (const t of ODDS.limits) if (t.max_odd === null || odd <= t.max_odd + 1e-9) return t.max_stake;
  return ODDS.limits[ODDS.limits.length - 1].max_stake;
}
const multiOdd = (odds) => Math.round(odds.reduce((a, b) => a * b, 1) * 100) / 100;
function conflict(a, b) {
  if (a.teams.includes("*") || b.teams.includes("*")) return true;
  return a.teams.some((t) => b.teams.includes(t)) || a.groups.some((g) => b.groups.includes(g));
}
function encodeTicket(tipo, valor, apelido, legs) {
  const payload = ["1", tipo, String(valor), apelido.replace(/\|/g, " "), legs.map((l) => `${l.id}@${l.odd.toFixed(2)}`).join(";")].join("|");
  const bytes = new TextEncoder().encode(payload);
  let sum = 0, bin = "";
  bytes.forEach((b, i) => { sum = (sum + (i + 1) * b) % 65536; bin += String.fromCharCode(b); });
  const b64 = btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  return `FDH-${b64}-${sum.toString(16).padStart(4, "0")}`;
}
function validate() {
  const legs = slip.ids.map((id) => SEL[id]);
  const valor = parseFloat(String(slip.valor).replace(",", "."));
  const errs = [];
  if (!legs.length) return { errs: ["Bilhete vazio."], legs, valor };
  if (ODDS.suspended) errs.push("Apostas suspensas por enquanto: as odds estão sendo atualizadas.");
  else legs.forEach((l) => { if (!l.open) errs.push(`Mercado fechado: ${l.desc}.`); });
  let odd = null;
  if (slip.tipo === "M") {
    if (legs.length < 2) errs.push("Múltipla precisa de pelo menos 2 seleções.");
    if (ODDS.max_multi_legs && legs.length > ODDS.max_multi_legs) errs.push(`Múltipla aceita no máximo ${ODDS.max_multi_legs} seleções.`);
    for (let i = 0; i < legs.length; i++) for (let j = i + 1; j < legs.length; j++)
      if (conflict(legs[i], legs[j])) errs.push(`Não dá para combinar "${legs[i].desc}" com "${legs[j].desc}": mesmo jogo, mesmo time ou mesma chave.`);
    odd = multiOdd(legs.map((l) => l.odd));
    if (valor > maxStake(odd)) errs.push(`Limite de ${brl(maxStake(odd))} para odd ${num(odd)}.`);
  } else {
    legs.forEach((l) => { if (valor > maxStake(l.odd)) errs.push(`Limite de ${brl(maxStake(l.odd))} para odd ${num(l.odd)} (${l.label}).`); });
  }
  if (!(valor > 0)) errs.push("Digite o valor.");
  if (ODDS.api_url) { if (!(slip.pin || "").trim()) errs.push("Digite seu PIN."); }
  else if (!slip.apelido.trim()) errs.push("Digite seu apelido.");
  return { errs, legs, valor, odd };
}

// ---------------------------------------------------------------- odds
function arrow(s) {
  if (s.prev == null || s.prev === s.odd) return "";
  return s.odd > s.prev ? `<span class="arr up" title="subiu de ${num(s.prev)}">▲</span>` : `<span class="arr down" title="caiu de ${num(s.prev)}">▼</span>`;
}
function selBtn(s) {
  const c = SEL[s.id];
  return `<button class="sel${slip.ids.includes(s.id) ? " on" : ""}" data-id="${esc(s.id)}"${c.open ? "" : " disabled"}>` +
    `<span class="lab">${esc(s.label)}</span><span class="odd">${arrow(s)}${num(s.odd)}</span></button>`;
}
function marketHtml(m, showTitle) {
  const isOpen = ODDS.suspended || SEL[m.sels[0].id].open;
  const head = showTitle || !isOpen ? `<div class="mk-title"><b>${esc(showTitle ? m.title : "")}</b>${isOpen ? "" : '<span class="closed">fechado</span>'}</div>` : "";
  return head + `<div class="sels${m.sels.some((s) => s.label.length > 22) ? " wide" : ""}">${m.sels.map(selBtn).join("")}</div>`;
}
function renderOdds() {
  const el = $("#tab-odds");
  if (!ODDS.week) { el.innerHTML = '<div class="empty">Temporada encerrada. Veja o placar final na aba Placar.</div>'; return; }
  let h = "";
  if (ODDS.suspended) h += '<div class="alert"><b>Apostas suspensas por enquanto.</b> As odds estão sendo atualizadas; volte daqui a pouco.</div>';
  ODDS.warnings.forEach((w) => { h += `<div class="alert">${esc(w)}</div>`; });
  const teams = Object.values(ODDS.teams).sort((a, b) => a.seed - b.seed);
  const andamento = teams.some((t) => t.jogaram);
  if (ODDS.live && !ODDS.suspended) h += '<div class="alert"><b>Jogo em andamento: apostas fechadas.</b> Reabrem depois do jogo, com as odds atualizadas pelos pontos de quem jogou.</div>';
  h += `<details><summary>Pontos esperados na semana ${ODDS.week}</summary><div class="scroll"><table><tr><th>Time</th><th>Esperado</th>${andamento ? "<th>Já fez</th><th>Faltam</th>" : ""}<th>Projeção</th><th>Média*</th></tr>` +
    teams.map((t) => `<tr><td>${t.seed}. ${esc(t.name)}</td><td><b>${num(t.exp, 1)}</b></td>${andamento ? `<td>${num(t.feito, 1)}</td><td>${t.faltam} jog.</td>` : ""}<td>${num(t.proj, 1)}</td><td>${num(ODDS.season_mean[Object.keys(ODDS.teams).find((k) => ODDS.teams[k] === t)], 1)}</td></tr>`).join("") +
    `</table></div><p class="note">Esperado = ${Math.round(ODDS.projection_weight * 100)}% da projeção da melhor escalação possível do elenco (${esc(ODDS.projection_source || "projeções")}, lesionados fora) + ${Math.round((1 - ODDS.projection_weight) * 100)}% da média. *Média da temporada puxada para a média da liga; sozinha, vale para as semanas seguintes.${andamento ? " Com a rodada em andamento, quem já jogou entra com os pontos reais e só o que falta jogar é projetado." : ""}</p></details>`;

  let sec = null, grp = null, open = false;
  const close = () => { if (open) { h += "</div>"; open = false; } };
  for (const m of ODDS.markets) {
    if (m.section !== sec) { close(); sec = m.section; grp = null; h += `<h2>${esc(sec)}</h2>`; }
    if (m.group) {
      if (m.group !== grp) { close(); grp = m.group; h += `<div class="card"><h3>${esc(m.group)}</h3><div class="note">${esc(m.note || "")}</div>`; open = true; }
      h += marketHtml(m, true);
    } else {
      close(); grp = null;
      h += `<div class="card">${marketHtml(m, true)}</div>`;
    }
  }
  close();
  el.innerHTML = h;
}

// ---------------------------------------------------------------- bilhete
function renderSlip() {
  slip.ids = slip.ids.filter((id) => SEL[id]);
  const bar = $("#slip-bar"), n = slip.ids.length;
  bar.hidden = n === 0;
  bar.textContent = `Bilhete · ${n} ${n === 1 ? "seleção" : "seleções"}`;
  if (n === 0 && $("#slip-ok").hidden) $("#sheet").hidden = true;
  document.querySelectorAll(".sel").forEach((b) => b.classList.toggle("on", slip.ids.includes(b.dataset.id)));
  document.querySelectorAll("#tipo button").forEach((b) => b.classList.toggle("on", b.dataset.tipo === slip.tipo));
  const { errs, legs, valor, odd } = validate();
  $("#slip-legs").innerHTML = legs.map((l) =>
    `<div class="sl"><div><small>${esc(l.ctx)}</small>${esc(l.label)}</div><div style="display:flex;align-items:center;gap:4px"><span class="odd">${num(l.odd)}</span><button class="x" data-rm="${esc(l.id)}" aria-label="Remover">✕</button></div></div>`).join("");
  $("#valor-label").textContent = slip.tipo === "S" && n > 1 ? "Valor em cada seleção (R$)" : "Valor (R$)";
  let sum = "";
  if (n) {
    const v = valor > 0 ? valor : 0;
    if (slip.tipo === "M") {
      sum = `<div>Odd da múltipla <b>${num(odd)}</b></div><div>Limite desta aposta <b>${brl(maxStake(odd))}</b></div><div>Retorno possível <b>${brl(v * odd)}</b></div>`;
    } else {
      const lim = Math.min(...legs.map((l) => maxStake(l.odd)));
      sum = `<div>Limite ${n > 1 ? "(menor entre as seleções)" : "desta aposta"} <b>${brl(lim)}</b></div>` +
        (n > 1 ? `<div>Total apostado <b>${brl(v * n)}</b></div>` : "") +
        `<div>Retorno possível${n > 1 ? " (se todas baterem)" : ""} <b>${brl(legs.reduce((a, l) => a + v * l.odd, 0))}</b></div>`;
    }
  }
  $("#slip-sum").innerHTML = sum;
  $("#slip-err").innerHTML = errs.map((e) => `<div>${esc(e)}</div>`).join("");
  $("#send").disabled = errs.length > 0 || SENDING;
  $("#send").textContent = SENDING ? "Enviando…" : ODDS.api_url ? "Apostar" : "Enviar no WhatsApp";
  $("#apelido-wrap").hidden = !!ODDS.api_url;
  $("#pin-wrap").hidden = !ODDS.api_url;
  save();
}
let SENDING = false;
// Envio direto: o servidor valida (PIN, limite, mercado aberto, odd atual) e grava a aposta.
async function sendToApi() {
  const { legs, valor } = validate();
  const code = encodeTicket(slip.tipo, valor, "", legs);
  SENDING = true; $("#slip-ok").hidden = true; renderSlip();
  let out;
  try {
    const res = await fetch(ODDS.api_url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code, pin: slip.pin.trim() }) });
    out = await res.json();
  } catch (e) {
    out = { ok: false, erro: "Não consegui falar com o servidor. Confira a internet e tente de novo." };
  }
  SENDING = false;
  if (out.ok) {
    const total = out.apostas.reduce((a, b) => a + b.valor, 0);
    const recibo = [`*FDH Bet* · aposta confirmada de ${out.apelido}`, ...out.apostas.map((b) => `${b.id}: ${b.pernas.map((p) => p.desc).join(" + ")} · ${brl(b.valor)} @ ${num(b.odd)}`)].join(String.fromCharCode(10));
    slip.ids = [];
    renderSlip();
    $("#sheet").hidden = false;
    $("#slip-legs").innerHTML = "";
    $("#slip-sum").innerHTML = "";
    $("#slip-err").innerHTML = "";
    $("#slip-ok").hidden = false;
    $("#slip-ok").innerHTML = `<b>Aposta confirmada, ${esc(out.apelido)}!</b><br>` +
      out.apostas.map((b) => `${esc(b.id)} · ${brl(b.valor)} @ ${num(b.odd)}`).join("<br>") +
      `<br>Total: ${brl(total)}. Aparece na aba Apostas em cerca de 1 minuto.` +
      (ODDS.whatsapp ? `<br><a target="_blank" rel="noopener" href="https://wa.me/${ODDS.whatsapp}?text=${encodeURIComponent(recibo)}">Mandar o recibo no WhatsApp</a>` : "");
    setTimeout(() => load().catch(() => {}), 60000);
  } else {
    renderSlip();
    $("#slip-err").innerHTML = `<div>${esc(out.erro || "Aposta recusada.")}</div>`;
    if (out.motivo === "mudou" || out.motivo === "fechado" || out.motivo === "suspenso") load().then(() => { $("#slip-err").innerHTML = `<div>${esc(out.erro)}</div>` + $("#slip-err").innerHTML; }).catch(() => {});
  }
}
function ticketText() {
  const { legs, valor, odd } = validate();
  const code = encodeTicket(slip.tipo, valor, slip.apelido.trim(), legs);
  const lines = [`*FDH Bet* · bilhete de ${slip.apelido.trim()}`];
  if (slip.tipo === "M") lines.push(`Múltipla · ${brl(valor)} · odd ${num(odd)}`);
  else lines.push(legs.length > 1 ? `Simples · ${brl(valor)} em cada (total ${brl(valor * legs.length)})` : `Simples · ${brl(valor)}`);
  legs.forEach((l, i) => lines.push(`${i + 1}. ${l.desc} @ ${num(l.odd)}`));
  const ret = slip.tipo === "M" ? valor * odd : legs.reduce((a, l) => a + valor * l.odd, 0);
  lines.push(`Retorno possível: ${brl(ret)}`, `Código: ${code}`);
  return lines.join("\n");
}

// ---------------------------------------------------------------- apostas e placar
const STATUS = { confirmada: "em aberto", ganhou: "ganhou", perdeu: "perdeu", anulada: "anulada", cancelada: "cancelada" };
function renderBets() {
  const el = $("#tab-apostas");
  if (!BETS.length) { el.innerHTML = '<div class="empty">Nenhuma aposta confirmada ainda.</div>'; return; }
  el.innerHTML = BETS.slice().reverse().map((b) => {
    const when = new Date(b.criada_em).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
    return `<div class="card"><div class="bet-head"><h3>${esc(b.apelido)}</h3><span class="badge ${esc(b.status)}">${STATUS[b.status] || esc(b.status)}</span></div>` +
      `<div class="note">${esc(b.id)} · ${b.tipo === "multipla" ? "múltipla" : "simples"} · ${when}</div>` +
      b.pernas.map((p) => `<div class="leg">${esc(p.desc)} <b>@ ${num(p.odd)}</b>${b.pernas.length > 1 && p.status !== "aberta" ? ` · ${esc(p.status)}` : ""}</div>`).join("") +
      `<div class="mk-title" style="margin-top:10px"><span>${brl(b.valor)} @ <b>${num(b.odd)}</b></span>` +
      `<span>${b.retorno != null ? "retorno " + brl(b.retorno) : "pode voltar " + brl(b.valor * b.odd)}</span></div></div>`;
  }).join("");
}
function renderBoard() {
  const el = $("#tab-placar");
  const settled = BETS.filter((b) => b.status === "ganhou" || b.status === "perdeu");
  const openBets = BETS.filter((b) => b.status === "confirmada");
  if (!settled.length && !openBets.length) { el.innerHTML = '<div class="empty">O placar aparece depois da primeira aposta.</div>'; return; }
  const rounds = [...new Set(settled.map((b) => b.rodada))].sort((a, b) => a - b);
  const tab = {};
  const row = (k) => (tab[k] = tab[k] || { open: 0, pot: 0, total: 0, r: {} });
  openBets.forEach((b) => { const t = row(b.apelido); t.open += b.valor; t.pot += b.valor * b.odd; });
  settled.forEach((b) => { const t = row(b.apelido), d = b.retorno - b.valor; t.total += d; t.r[b.rodada] = (t.r[b.rodada] || 0) + d; });
  const cls = (x) => (x > 0 ? "pos" : x < 0 ? "neg" : "");
  const sig = (x) => (x > 0 ? "+" : x < 0 ? "−" : "") + num(Math.abs(x));
  const casa = { total: 0, r: {} };
  Object.values(tab).forEach((t) => { casa.total -= t.total; rounds.forEach((r) => { casa.r[r] = (casa.r[r] || 0) - (t.r[r] || 0); }); });
  const line = (name, t, strong) => `<tr><td>${strong ? "<b>" + esc(name) + "</b>" : esc(name)}</td>` +
    rounds.map((r) => `<td class="${cls(t.r[r] || 0)}">${t.r[r] ? sig(t.r[r]) : "–"}</td>`).join("") +
    `<td class="${cls(t.total)}"><b>${sig(t.total)}</b></td><td>${t.open ? num(t.open) : "–"}</td><td>${t.pot ? num(t.pot) : "–"}</td></tr>`;
  el.innerHTML = `<h2>Lucro e prejuízo (R$)</h2><div class="card scroll"><table><tr><th>Quem</th>${rounds.map((r) => `<th>${r < 15 ? "Antes" : "Sem " + r}</th>`).join("")}<th>Total</th><th>Em aberto</th><th>Pode voltar</th></tr>` +
    Object.entries(tab).sort((a, b) => b[1].total - a[1].total).map(([k, t]) => line(k, t)).join("") +
    line("Casa", { ...casa, open: 0, pot: 0 }, true) + `</table></div><p class="note">Só entram apostas já liquidadas. "Em aberto" é o valor apostado que ainda espera resultado; "Pode voltar" é quanto a pessoa recebe se todas as apostas em aberto baterem.</p>`;
}

// ---------------------------------------------------------------- carga e eventos
async function load() {
  const t = Date.now();
  const [o, b] = await Promise.all([fetch(`data/odds.json?t=${t}`).then((r) => r.json()), fetch(`data/bets.json?t=${t}`).then((r) => r.json())]);
  ODDS = o; BETS = b.bets; SEL = {};
  for (const m of ODDS.markets) for (const s of m.sels) {
    const ctx = [m.group, m.title].filter(Boolean).join(" · ");
    SEL[s.id] = { ...s, ctx, desc: `${ctx}: ${s.label}`, open: !ODDS.suspended && m.open && Date.now() < Date.parse(m.closes_at) };
  }
  const when = new Date(ODDS.updated_at).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  $("#sub").textContent = (ODDS.week ? `Semana ${ODDS.week} · ` : "") + `odds atualizadas em ${when}` + (ODDS.frozen ? " · linhas travadas" : "");
  renderOdds(); renderBets(); renderBoard(); renderSlip();
}

document.addEventListener("click", (e) => {
  const sel = e.target.closest(".sel");
  if (sel && !sel.disabled) {
    const id = sel.dataset.id, i = slip.ids.indexOf(id);
    if (i >= 0) slip.ids.splice(i, 1); else slip.ids.push(id);
    return renderSlip();
  }
  const rm = e.target.closest("[data-rm]");
  if (rm) { slip.ids = slip.ids.filter((x) => x !== rm.dataset.rm); return renderSlip(); }
  const tab = e.target.closest("nav button");
  if (tab) {
    document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b === tab));
    ["odds", "apostas", "placar"].forEach((t) => { $("#tab-" + t).hidden = t !== tab.dataset.tab; });
    return window.scrollTo(0, 0);
  }
  const tipo = e.target.closest("#tipo button");
  if (tipo) { slip.tipo = tipo.dataset.tipo; return renderSlip(); }
  if (e.target.id === "slip-bar") { $("#sheet").hidden = false; return; }
  if (e.target.id === "sheet-close" || e.target.id === "sheet") { $("#sheet").hidden = true; $("#slip-ok").hidden = true; return; }
  if (e.target.id === "clear") { slip.ids = []; return renderSlip(); }
  if (e.target.id === "send" && ODDS.api_url) return sendToApi();
  if (e.target.id === "send") {
    const text = ticketText();
    if (ODDS.whatsapp) window.open(`https://wa.me/${ODDS.whatsapp}?text=${encodeURIComponent(text)}`, "_blank");
    else navigator.clipboard.writeText(text).then(() => alert("Bilhete copiado. Cole no WhatsApp do Henri."), () => prompt("Copie o bilhete:", text));
  }
});
function applyTheme(t) {
  document.documentElement.dataset.theme = t;
  localStorage.setItem("fdh-theme", t);
  $("#theme").textContent = t === "dark" ? "☀ Modo claro" : "🌙 Modo escuro";
  document.querySelector('meta[name="theme-color"]').content = t === "dark" ? "#0f1115" : "#f4f5f7";
}
applyTheme(document.documentElement.dataset.theme || "dark");
$("#theme").addEventListener("click", () => applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
$("#apelido").value = slip.apelido; $("#valor").value = slip.valor;
$("#apelido").addEventListener("input", (e) => { slip.apelido = e.target.value; renderSlip(); });
$("#pin").value = slip.pin || "";
$("#pin").addEventListener("input", (e) => { slip.pin = e.target.value; renderSlip(); });
$("#valor").addEventListener("input", (e) => { slip.valor = e.target.value; renderSlip(); });

load().catch((err) => { $("#sub").textContent = "Erro ao carregar as odds: " + err.message; });
setInterval(() => load().catch(() => {}), 5 * 60 * 1000);
