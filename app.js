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
  const teams = Object.values(ODDS.teams).filter((t) => t.ativo !== false).sort((a, b) => a.seed - b.seed);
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
      sum = `<div>Odd da múltipla <b>${num(odd)}</b></div><div>Limite desta aposta <b>${brl(maxStake(odd))}</b></div><div>Lucro possível <b>${brl(v * odd - v)}</b></div>`;
    } else {
      const lim = Math.min(...legs.map((l) => maxStake(l.odd)));
      sum = `<div>Limite ${n > 1 ? "(menor entre as seleções)" : "desta aposta"} <b>${brl(lim)}</b></div>` +
        (n > 1 ? `<div>Total apostado <b>${brl(v * n)}</b></div>` : "") +
        `<div>Lucro possível${n > 1 ? " (se todas baterem)" : ""} <b>${brl(legs.reduce((a, l) => a + v * l.odd - v, 0))}</b></div>`;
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
  const ret = slip.tipo === "M" ? valor * odd - valor : legs.reduce((a, l) => a + valor * l.odd - valor, 0);
  lines.push(`Lucro possível: ${brl(ret)}`, `Código: ${code}`);
  return lines.join("\n");
}

// ---------------------------------------------------------------- apostas e placar
const STATUS = { confirmada: "em aberto", ganhou: "ganhou", perdeu: "perdeu", anulada: "anulada", cancelada: "cancelada" };
// ---------------------------------------------------------------- aba Apostas
const betsUI = Object.assign({ quem: "", st: "abertas", ord: "recentes", min: [] }, JSON.parse(localStorage.getItem("fdh-apostas") || "{}"));
const saveUI = () => localStorage.setItem("fdh-apostas", JSON.stringify(betsUI));
const sig = (x) => (x > 0 ? "+" : x < 0 ? "−" : "") + num(Math.abs(x));
const cls = (x) => (x > 0.005 ? "pos" : x < -0.005 ? "neg" : "");
const oddTxt = (o) => (o >= 100 ? num(o, 0) : num(o));
const pct = (p) => (p > 0 && p < 0.01 ? "menos de 1%" : p > 0.99 && p < 1 ? "mais de 99%" : Math.round(p * 100) + "%");
const live = (b) => (b.status === "confirmada" && ODDS.bets_live ? ODDS.bets_live[b.id] : null);

// Odd de hoje comparada com a que a pessoa pegou: odd menor hoje = a aposta ficou mais provável.
function oddNow(took, now) {
  if (now === undefined) return "";
  if (now === null) return '<span class="now bad">hoje sem chance</span>';
  const k = now < took - 0.005 ? "good" : now > took + 0.005 ? "bad" : "flat";
  return `<span class="now ${k}">hoje ${oddTxt(now)}<i>${{ good: "melhorou", bad: "piorou", flat: "igual" }[k]}</i></span>`;
}
function projHtml(pr) {
  if (!pr) return "";
  let bar = "";
  if (pr.bar) {
    const max = Math.max(pr.bar.val, pr.bar.line, 1) * 1.18, w = (x) => Math.max(0, Math.min(100, (x / max) * 100)).toFixed(1);
    bar = `<div class="bar"><span class="bar-proj" style="width:${w(pr.bar.val)}%"></span><span class="bar-done" style="width:${w(pr.bar.done)}%"></span>` +
      `<span class="bar-line" style="left:${w(pr.bar.line)}%"></span></div>`;
  }
  return `<div class="proj ${pr.ok ? "ok" : "no"}"><div class="proj-txt"><span><span class="dot"></span>${esc(pr.txt)}</span><span>${esc(pr.need)}</span></div>${bar}</div>`;
}
// ---- detalhes de uma aposta (abre ao clicar em "Mais detalhes")
const MARGEM = 1.08;
const sideKey = (id) => { const p = id.split(":"); return p[0] === "hc" || p[0] === "tot" ? p.slice(0, 5).join(":") : p[0] === "pts" ? p.slice(0, 4).join(":") : id; };
function legTeams(id) {
  const p = id.split(":");
  if (["ml", "hc", "tot", "mg"].includes(p[0])) return { week: +p[1], teams: [p[2], p[3]] };
  if (["pts", "hi", "lo"].includes(p[0])) return { week: +p[1], teams: [p[2]] };
  if (["champ", "final", "third", "tloser", "tfinal"].includes(p[0])) return { teams: [p[1]], longo: p[0][0] === "t" && p[0] !== "third" ? "toilet" : "playoff" };
  if (p[0] === "exact" || p[0] === "texact") return { teams: p[1].split("-"), longo: p[0] === "texact" ? "toilet" : "playoff" };
  return { teams: [] };
}
function lineupHtml(rid) {
  const t = ODDS.teams[rid];
  if (!t || !t.starters) return "";
  const rows = t.starters.map((s) => `<tr class="${s.played ? "played" : ""}"><td>${esc(s.name)} <i>${esc(s.pos)} · ${esc(s.team || "–")}</i></td>` +
    `<td>${s.played ? `<b>${num(s.real, 1)}</b>` : num(s.proj, 1)}</td><td>${s.played ? "já jogou" : "a jogar"}</td></tr>`).join("");
  return `<div class="lineup"><div class="lineup-head"><b>${esc(t.name)}</b><span>${t.jogaram ? `já fez ${num(t.feito, 1)} · ` : ""}projeção ${num(t.proj, 1)}</span></div>` +
    `<table><tr><th>Jogador</th><th>Pontos</th><th></th></tr>${rows}</table></div>`;
}
function legDetail(b, p, l) {
  const info = legTeams(p.id), parts = [], kind = p.id.split(":")[0];
  if (l) {
    const antes = 1 / (p.odd * MARGEM), d = l.p - antes;
    parts.push(`<div class="kv"><span>Chance quando apostou</span><b>${pct(Math.min(1, antes))}</b></div>` +
      `<div class="kv"><span>Chance hoje</span><b class="${cls(d)}">${pct(l.p)}</b></div>`);
  }
  if (info.week === ODDS.week && p.status === "aberta") {
    const ts = info.teams.map((r) => ODDS.teams[r]).filter(Boolean);
    if ((kind === "pts" || kind === "tot") && ts.length) {
      const q = p.id.split(":"), linha = +q[q.length - 1], over = q[q.length - 2] === "o";
      const feito = ts.reduce((a, t) => a + (t.feito || 0), 0), faltam = ts.reduce((a, t) => a + (t.faltam || 0), 0), resto = linha - feito;
      parts.push(`<div class="kv"><span>${over ? "Faltam para bater a linha" : "Folga até estourar a linha"}</span><b>${resto > 0 ? num(resto, 1) + " pts" : over ? "já bateu" : "já estourou"}</b></div>` +
        `<div class="kv"><span>Jogadores ainda por jogar</span><b>${faltam}</b></div>`);
    }
    parts.push(info.teams.map(lineupHtml).join(""));
  }
  if (info.longo) {
    const rows = info.teams.map((r) => {
      const a = SEL[(info.longo === "toilet" ? "tfinal:" : "final:") + r], c = SEL[(info.longo === "toilet" ? "tloser:" : "champ:") + r];
      return `<tr><td>${esc(ODDS.names[r] || r)}</td><td>${a ? pct(a.p) : "–"}</td><td>${c ? pct(c.p) : "–"}</td></tr>`;
    }).join("");
    parts.push(`<div class="lineup lt"><table><tr><th>Time</th><th>${info.longo === "toilet" ? "Vai à final do toilet" : "Chega à final"}</th><th>${info.longo === "toilet" ? "Paga a prenda" : "É campeão"}</th></tr>${rows}</table></div>`);
  }
  const k = sideKey(p.id), outros = [...new Set(BETS.filter((x) => x.id !== b.id && x.status === "confirmada" && x.pernas.some((y) => sideKey(y.id) === k)).map((x) => x.apelido))];
  parts.push(`<div class="kv"><span>Quem mais apostou nisso</span><b>${outros.length ? esc(outros.join(", ")) : "ninguém"}</b></div>`);
  return parts.join("");
}
function detailHtml(b, lv) {
  const multi = b.pernas.length > 1, lucro = b.valor * b.odd - b.valor;
  const quando = new Date(b.criada_em).toLocaleString("pt-BR", { weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  let h = `<div class="kv"><span>Lucro se bater</span><b class="pos">${sig(lucro)}</b></div>`;
  if (lv && multi) {
    const antes = b.pernas.reduce((a, p) => a / (p.odd * MARGEM), 1), dificil = b.pernas.map((p, i) => ({ p, c: lv.legs[i].p })).filter((x) => x.p.status === "aberta").sort((x, y) => x.c - y.c)[0];
    h += `<div class="kv"><span>Chance da múltipla quando apostou</span><b>${pct(antes)}</b></div><div class="kv"><span>Chance da múltipla hoje</span><b class="${cls(lv.p - antes)}">${pct(lv.p)}</b></div>`;
    if (dificil) h += `<div class="kv"><span>Perna mais difícil hoje</span><b>${esc(dificil.p.desc)} (${pct(dificil.c)})</b></div>`;
  }
  h += `<div class="kv"><span>Feita</span><b>${quando} · ${b.origem === "site" ? "pelo site" : "confirmada pelo Henri"}</b></div>`;
  if (b.liquidada_em) h += `<div class="kv"><span>Liquidada</span><b>${new Date(b.liquidada_em).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })}</b></div>`;
  h += b.pernas.map((p, i) => `<div class="more-leg">${multi ? `<h4>${i + 1}. ${esc(p.desc)}</h4>` : ""}${legDetail(b, p, lv ? lv.legs[i] : null)}</div>`).join("");
  return `<div class="more">${h}</div>`;
}
// Selo do cartão minimizado: a aposta vale mais ou menos do que foi apostado (pelo valor de encerrar).
function trendChip(d, valor) {
  const k = d > valor * 0.02 ? "good" : d < -valor * 0.02 ? "bad" : "flat";
  return `<span class="trend ${k}" title="Valor de encerrar hoje comparado ao apostado">${{ good: "▲ melhor", bad: "▼ pior", flat: "= igual" }[k]}<i>${k === "flat" ? "" : sig(d)}</i></span>`;
}
const openDet = new Set();
function betCard(b) {
  const lv = live(b), multi = b.pernas.length > 1, min = betsUI.min.includes(b.id), det = openDet.has(b.id);
  const when = new Date(b.criada_em).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  const head = `<button class="bet-head" data-min="${esc(b.id)}" aria-expanded="${!min}" title="${min ? "Expandir" : "Minimizar"}"><div class="bet-who"><h3>${esc(b.apelido)}</h3>` +
    `<div class="meta">${min ? `${brl(b.valor)} @ ${num(b.odd)} · ${esc(multi ? `múltipla de ${b.pernas.length}` : b.pernas[0].desc)}` : `${esc(b.id)} · ${multi ? `múltipla de ${b.pernas.length}` : "simples"} · ${when}`}</div></div>` +
    (min && lv ? trendChip(lv.cashout - b.valor, b.valor) : "") +
    (min && (b.status === "ganhou" || b.status === "perdeu") ? `<span class="trend ${b.status === "ganhou" ? "good" : "bad"}">${sig((b.retorno || 0) - b.valor)}</span>` : "") +
    `<span class="badge ${esc(b.status)}">${STATUS[b.status] || esc(b.status)}</span><span class="chev" aria-hidden="true"></span></button>`;
  if (min) return `<article class="bet min ${esc(b.status)}" id="bet-${esc(b.id)}">${head}</article>`;
  const legs = b.pernas.map((p, i) => {
    const cut = p.desc.lastIndexOf(": "), l = lv ? lv.legs[i] : null;
    const mark = { ganhou: '<span class="mark won">✓</span>', perdeu: '<span class="mark lost">✕</span>' }[p.status] || "";
    return `<div class="bleg"><div class="bleg-main"><div class="bleg-txt"><small>${esc(cut > 0 ? p.desc.slice(0, cut) : "Aposta")}</small>` +
      `<b>${mark}${esc(cut > 0 ? p.desc.slice(cut + 2) : p.desc)}</b></div>` +
      `<div class="bleg-odd"><span class="took">${num(p.odd)}</span>${p.status === "aberta" && l ? oddNow(p.odd, l.odd) : ""}</div></div>${l && p.status === "aberta" ? projHtml(l.proj) : ""}</div>`;
  }).join("");
  let foot;
  if (b.status === "confirmada") {
    const d = lv ? lv.cashout - b.valor : 0;
    foot = `<div class="stat"><small>Apostou</small><b>${brl(b.valor)}</b></div><div class="stat"><small>Pode ganhar</small><b class="pos">${sig(b.valor * b.odd - b.valor)}</b></div>` +
      (lv ? `<div class="stat"><small>Encerrar hoje*</small><b class="${cls(d)}">${Math.abs(d) < 0.005 ? "0,00" : sig(d)}</b></div>` : "");
  } else {
    const d = (b.retorno || 0) - b.valor;
    foot = `<div class="stat"><small>Apostou</small><b>${brl(b.valor)}</b></div><div class="stat"><small>Odd</small><b>${num(b.odd)}</b></div>` +
      `<div class="stat"><small>${d > 0 ? "Ganhou" : d < 0 ? "Perdeu" : "Resultado"}</small><b class="${cls(d)}">${Math.abs(d) < 0.005 ? "0,00" : sig(d)}</b></div>`;
  }
  const chance = lv ? `<div class="chance"><div class="chance-txt"><span>Chance hoje: <b>${pct(lv.p)}</b></span>` +
    (multi ? `<span>múltipla ${num(b.odd)} ${lv.odd === null ? "· hoje sem chance" : "· hoje " + oddTxt(lv.odd)}</span>` : "") +
    `</div><div class="meter"><span style="width:${Math.max(1, Math.round(lv.p * 100))}%"></span></div></div>` : "";
  return `<article class="bet ${esc(b.status)}" id="bet-${esc(b.id)}">${head}${legs}${chance}<div class="bet-foot">${foot}</div>` +
    `<button class="det-btn" data-det="${esc(b.id)}" aria-expanded="${det}">${det ? "Menos detalhes" : "Mais detalhes"}<span class="chev" aria-hidden="true"></span></button>${det ? detailHtml(b, lv) : ""}</article>`;
}
function renderBets() {
  const el = $("#tab-apostas");
  if (!BETS.length) { el.innerHTML = '<div class="empty">Nenhuma aposta confirmada ainda.</div>'; return; }
  const count = {};
  BETS.forEach((b) => { count[b.apelido] = (count[b.apelido] || 0) + 1; });
  const people = Object.keys(count).sort((a, b) => a.localeCompare(b, "pt-BR", { sensitivity: "base" }));
  if (betsUI.quem && !count[betsUI.quem]) betsUI.quem = "";
  const mine = BETS.filter((b) => !betsUI.quem || b.apelido === betsUI.quem);
  const abertas = mine.filter((b) => b.status === "confirmada"), fechadas = mine.filter((b) => b.status !== "confirmada");
  const list = (betsUI.st === "abertas" ? abertas : betsUI.st === "encerradas" ? fechadas : mine).slice();
  const mom = (b) => { const l = live(b); return l ? l.cashout / b.valor : b.status === "ganhou" ? 99 : b.status === "perdeu" ? -1 : 1; };
  const order = {
    recentes: (a, b) => Date.parse(b.criada_em) - Date.parse(a.criada_em), melhor: (a, b) => mom(b) - mom(a), pior: (a, b) => mom(a) - mom(b),
    retorno: (a, b) => b.valor * (b.odd - 1) - a.valor * (a.odd - 1), valor: (a, b) => b.valor - a.valor,
  };
  list.sort(order[betsUI.ord] || order.recentes);

  const sum = (xs, f) => xs.reduce((a, b) => a + f(b), 0);
  const stake = sum(abertas, (b) => b.valor), pot = sum(abertas, (b) => b.valor * b.odd - b.valor);
  const comLive = abertas.filter(live), cash = sum(comLive, (b) => live(b).cashout), dCash = cash - sum(comLive, (b) => b.valor);
  const liq = sum(fechadas.filter((b) => b.status === "ganhou" || b.status === "perdeu"), (b) => b.retorno - b.valor);
  const chip = (v, label, n) => `<button class="chip${betsUI.quem === v ? " on" : ""}" data-quem="${esc(v)}">${esc(label)}<i>${n}</i></button>`;
  const seg = (v, label, n) => `<button data-st="${v}" class="${betsUI.st === v ? "on" : ""}">${label} <i>${n}</i></button>`;
  const opt = (v, label) => `<option value="${v}"${betsUI.ord === v ? " selected" : ""}>${label}</option>`;

  el.innerHTML =
    `<div class="chips" role="group" aria-label="Filtrar por pessoa">${chip("", "Todos", BETS.length)}${people.map((p) => chip(p, p, count[p])).join("")}</div>` +
    `<h2>${betsUI.quem ? "Apostas de " + esc(betsUI.quem) : "Todas as apostas"}</h2>` +
    `<div class="tiles"><div class="tile"><small>Em aberto</small><b>${brl(stake)}</b><i>${abertas.length} ${abertas.length === 1 ? "aposta" : "apostas"}</i></div>` +
    `<div class="tile"><small>Pode ganhar</small><b class="${cls(pot)}">${abertas.length ? sig(pot) : "–"}</b><i>lucro se tudo bater</i></div>` +
    `<div class="tile"><small>Encerrar hoje*</small><b class="${cls(dCash)}">${comLive.length ? (Math.abs(dCash) < 0.005 ? "0,00" : sig(dCash)) : "–"}</b><i>${comLive.length ? "resultado se encerrasse tudo" : "sem apostas abertas"}</i></div>` +
    `<div class="tile"><small>Já liquidado</small><b class="${cls(liq)}">${fechadas.length ? sig(liq) : "–"}</b><i>${fechadas.length} ${fechadas.length === 1 ? "encerrada" : "encerradas"}, valor líquido</i></div></div>` +
    `<div class="toolbar"><div class="seg mini">${seg("abertas", "Abertas", abertas.length)}${seg("encerradas", "Encerradas", fechadas.length)}${seg("todas", "Todas", mine.length)}</div>` +
    `<select id="ord" aria-label="Ordenar apostas">${opt("recentes", "Mais recentes")}${opt("melhor", "Melhor momento")}${opt("pior", "Pior momento")}${opt("retorno", "Maior lucro possível")}${opt("valor", "Maior valor apostado")}</select></div>` +
    (list.length > 1 ? `<div class="fold"><span>Toque no nome para minimizar uma aposta</span><button data-fold="${list.every((b) => betsUI.min.includes(b.id)) ? "abrir" : "fechar"}">${list.every((b) => betsUI.min.includes(b.id)) ? "Expandir todas" : "Minimizar todas"}</button></div>` : "") +
    (list.length ? list.map(betCard).join("") : '<div class="empty">Nenhuma aposta neste filtro.</div>') +
    `<details class="help"><summary>Como ler esta tela</summary><ul>` +
    `<li><b>Minimizar</b>: toque no nome de uma aposta para recolher o cartão; toque de novo para abrir. Minimizada, a aposta mostra se está <span class="pos">melhor</span> ou <span class="neg">pior</span> do que quando foi feita (valor de encerrar comparado ao apostado). <b>Mais detalhes</b> mostra a escalação com os pontos de cada jogador, a chance de quando você apostou e quem mais está na mesma aposta.</li><li><b>Odd de hoje</b>: quanto a mesma aposta, na mesma linha, pagaria agora. Se a odd de hoje é <span class="pos">menor</span> que a sua, a aposta ficou mais provável (melhorou); se é <span class="neg">maior</span>, ficou mais difícil.</li>` +
    `<li><b>Projeção</b>: a projeção atual do Sleeper para o que a aposta precisa, já somando os pontos de quem jogou. Na barra, a parte escura é o que já foi feito, a clara é o que falta e o risco é a sua linha. Bolinha verde: hoje a projeção está do seu lado. As odds usam metade projeção e metade média da temporada, então nem sempre andam igual à projeção.</li>` +
    `<li><b>Chance hoje</b>: probabilidade de a aposta inteira bater, pelo mesmo modelo que gera as odds.</li>` +
    `<li><b>Valores líquidos</b>: é tudo pós-pago, então os números mostram só o lucro ou o prejuízo, sem contar o valor apostado.</li><li><b>*Encerrar hoje</b>: quanto você ganharia ou perderia se a aposta fosse encerrada agora (valor apostado × sua odd ÷ odd de hoje, menos o apostado). Aposta que não mexeu vale zero. É só uma referência para saber como você está: não dá para encerrar de verdade.</li>` +
    `</ul><p class="note">Atualizado junto com as odds${ODDS.live ? "; com jogo em andamento, os números mudam só depois que ele acaba" : ""}.</p></details>`;
}
function renderBoard() {
  const el = $("#tab-placar");
  const settled = BETS.filter((b) => b.status === "ganhou" || b.status === "perdeu");
  const openBets = BETS.filter((b) => b.status === "confirmada");
  if (!settled.length && !openBets.length) { el.innerHTML = '<div class="empty">O placar aparece depois da primeira aposta.</div>'; return; }
  const rounds = [...new Set(settled.map((b) => b.rodada))].sort((a, b) => a - b);
  const tab = {};
  const row = (k) => (tab[k] = tab[k] || { open: 0, pot: 0, total: 0, r: {} });
  openBets.forEach((b) => { const t = row(b.apelido); t.open += b.valor; t.pot += b.valor * b.odd - b.valor; });
  settled.forEach((b) => { const t = row(b.apelido), d = b.retorno - b.valor; t.total += d; t.r[b.rodada] = (t.r[b.rodada] || 0) + d; });
  const casa = { total: 0, r: {} };
  Object.values(tab).forEach((t) => { casa.total -= t.total; rounds.forEach((r) => { casa.r[r] = (casa.r[r] || 0) - (t.r[r] || 0); }); });
  const line = (name, t, strong) => `<tr><td>${strong ? "<b>" + esc(name) + "</b>" : esc(name)}</td>` +
    rounds.map((r) => `<td class="${cls(t.r[r] || 0)}">${t.r[r] ? sig(t.r[r]) : "–"}</td>`).join("") +
    `<td class="${cls(t.total)}"><b>${sig(t.total)}</b></td><td>${t.open ? num(t.open) : "–"}</td><td>${t.pot ? num(t.pot) : "–"}</td></tr>`;
  el.innerHTML = `<h2>Lucro e prejuízo (R$)</h2><div class="card scroll"><table><tr><th>Quem</th>${rounds.map((r) => `<th>${r < 15 ? "Antes" : "Sem " + r}</th>`).join("")}<th>Total</th><th>Em aberto</th><th>Pode ganhar</th></tr>` +
    Object.entries(tab).sort((a, b) => b[1].total - a[1].total).map(([k, t]) => line(k, t)).join("") +
    line("Casa", { ...casa, open: 0, pot: 0 }, true) + `</table></div><p class="note">Tudo é pós-pago e em valor líquido: quem apostou R$ 50 a 2,00 e ganhou aparece com +50; se perdeu, com −50. Só entram apostas já liquidadas. "Em aberto" é o valor apostado que ainda espera resultado; "Pode ganhar" é o lucro se todas as apostas em aberto baterem.</p>`;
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
  const mn = e.target.closest("[data-min]"), dt = e.target.closest("[data-det]"), fold = e.target.closest("[data-fold]");
  if (mn || dt) {
    const id = (mn || dt).dataset[mn ? "min" : "det"], bet = BETS.find((x) => x.id === id);
    if (mn) { betsUI.min = betsUI.min.includes(id) ? betsUI.min.filter((x) => x !== id) : betsUI.min.concat(id); saveUI(); }
    else if (openDet.has(id)) openDet.delete(id); else openDet.add(id);
    const card = document.getElementById("bet-" + id);
    if (bet && card) card.outerHTML = betCard(bet);
    return;
  }
  if (fold) {
    const ids = [...document.querySelectorAll("#tab-apostas .bet")].map((x) => x.id.slice(4));
    betsUI.min = fold.dataset.fold === "fechar" ? [...new Set(betsUI.min.concat(ids))] : betsUI.min.filter((x) => !ids.includes(x));
    saveUI();
    return renderBets();
  }
  const quem = e.target.closest("[data-quem]"), st = e.target.closest("[data-st]");
  if (quem || st) {
    if (quem) betsUI.quem = quem.dataset.quem; else betsUI.st = st.dataset.st;
    localStorage.setItem("fdh-apostas", JSON.stringify(betsUI));
    const x = quem ? $(".chips").scrollLeft : 0;
    renderBets();
    if (quem) $(".chips").scrollLeft = x;
    return;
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
document.addEventListener("change", (e) => {
  if (e.target.id === "ord") { betsUI.ord = e.target.value; localStorage.setItem("fdh-apostas", JSON.stringify(betsUI)); renderBets(); }
});
$("#apelido").value = slip.apelido; $("#valor").value = slip.valor;
$("#apelido").addEventListener("input", (e) => { slip.apelido = e.target.value; renderSlip(); });
$("#pin").value = slip.pin || "";
$("#pin").addEventListener("input", (e) => { slip.pin = e.target.value; renderSlip(); });
$("#valor").addEventListener("input", (e) => { slip.valor = e.target.value; renderSlip(); });

load().catch((err) => { $("#sub").textContent = "Erro ao carregar as odds: " + err.message; });
setInterval(() => load().catch(() => {}), 5 * 60 * 1000);
