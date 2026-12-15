"use strict";
// Validação de um bilhete contra odds.json e montagem das entradas de bets.json.
// Mesmas regras de fdh/model.py e fdh/bets.py (limites, múltiplas, correlação, mercado aberto, odd igual).

class BetError extends Error {
  constructor(code, message, extra) {
    super(message);
    this.code = code;
    this.extra = extra || {};
  }
}

function checksum(bytes) {
  let sum = 0;
  for (let i = 0; i < bytes.length; i++) sum = (sum + (i + 1) * bytes[i]) % 65536;
  return sum.toString(16).padStart(4, "0");
}

function decodeTicket(code) {
  code = String(code || "").trim();
  const m = /^FDH-([A-Za-z0-9_-]+)-([0-9a-fA-F]{4})$/.exec(code);
  if (!m) throw new BetError("codigo", "Código de bilhete inválido.");
  const raw = Buffer.from(m[1].replace(/-/g, "+").replace(/_/g, "/"), "base64");
  if (checksum(raw) !== m[2].toLowerCase()) throw new BetError("codigo", "Código de bilhete corrompido.");
  const parts = raw.toString("utf8").split("|");
  if (parts.length !== 5 || parts[0] !== "1" || !["S", "M"].includes(parts[1])) throw new BetError("codigo", "Versão de bilhete desconhecida.");
  if (!/^\d+(\.\d{1,2})?$/.test(parts[2])) throw new BetError("valor", "Valor inválido.");
  const legs = parts[4].split(";").map((p) => {
    const i = p.lastIndexOf("@");
    const odd = Number(p.slice(i + 1));
    if (i < 1 || !(odd > 1)) throw new BetError("codigo", "Seleção inválida no bilhete.");
    return { id: p.slice(0, i), odd };
  });
  return { tipo: parts[1], valor: Number(parts[2]), apelido: parts[3], legs };
}

function maxStake(odd, limits) {
  for (const t of limits) if (t.max_odd === null || odd <= t.max_odd + 1e-9) return t.max_stake;
  return limits[limits.length - 1].max_stake;
}
const multiOdd = (odds) => Math.round(odds.reduce((a, b) => a * b, 1) * 100) / 100;
function conflict(a, b) {
  if (a.teams.includes("*") || b.teams.includes("*")) return true;
  return a.teams.some((t) => b.teams.includes(t)) || a.groups.some((g) => b.groups.includes(g));
}
// Chave da seleção sem a linha (handicap, total, pontos), igual a side_key do Python.
function sideKey(id) {
  const p = id.split(":");
  if (p[0] === "hc" || p[0] === "tot") return p.slice(0, 5).join(":");
  if (p[0] === "pts") return p.slice(0, 4).join(":");
  return id;
}
const iso = (d) => d.toISOString().replace(/\.\d{3}Z$/, "Z");
const brl = (x) => "R$ " + x.toFixed(2).replace(".", ",");

/** Valida o bilhete e devolve as novas entradas de bets.json. Lança BetError se não puder aceitar. */
function buildBets(ticket, apelido, odds, bets, now) {
  if (odds.suspended) throw new BetError("suspenso", "Apostas suspensas por enquanto. Tente mais tarde.");
  // Se já existe aposta mais nova que as odds publicadas, a reprecificação ainda está rodando.
  const last = bets.reduce((a, b) => (b.criada_em > a ? b.criada_em : a), "");
  if (last > odds.updated_at) throw new BetError("atualizando", "As odds estão sendo atualizadas por causa de outra aposta. Tente de novo em 1 minuto.");
  if (!(ticket.valor > 0)) throw new BetError("valor", "Valor inválido.");
  if (!ticket.legs.length || ticket.legs.length > 12) throw new BetError("codigo", "Bilhete vazio ou grande demais.");

  const cur = {};
  for (const m of odds.markets) for (const s of m.sels) {
    cur[s.id] = { ...s, desc: [m.group, m.title].filter(Boolean).join(" · ") + ": " + s.label, open: m.open && iso(now) < m.closes_at };
  }
  const legs = [], changed = [];
  const seen = new Set();
  for (const l of ticket.legs) {
    const c = cur[l.id];
    if (seen.has(l.id)) throw new BetError("codigo", "Seleção repetida no bilhete.");
    seen.add(l.id);
    if (!c) throw new BetError("mudou", "Uma seleção do bilhete não está mais disponível (a linha mudou). Monte o bilhete de novo.");
    if (!c.open) throw new BetError("fechado", `Mercado fechado: ${c.desc}.`);
    if (Math.abs(c.odd - l.odd) > 1e-9) changed.push({ desc: c.desc, bilhete: l.odd, atual: c.odd });
    legs.push(c);
  }
  if (changed.length) {
    throw new BetError("mudou", "A odd mudou: " + changed.map((x) => `${x.desc} era ${x.bilhete.toFixed(2)}, agora ${x.atual.toFixed(2)}`).join("; ") + ". Confira e envie de novo.", { changed });
  }
  const groups = ticket.tipo === "M" ? [legs] : legs.map((l) => [l]);
  if (ticket.tipo === "M") {
    if (legs.length < 2) throw new BetError("multipla", "Múltipla precisa de pelo menos 2 seleções.");
    if (odds.max_multi_legs && legs.length > odds.max_multi_legs) throw new BetError("multipla", `Múltipla aceita no máximo ${odds.max_multi_legs} seleções.`);
    for (let i = 0; i < legs.length; i++) for (let j = i + 1; j < legs.length; j++) {
      if (conflict(legs[i], legs[j])) throw new BetError("multipla", `Não dá para combinar "${legs[i].desc}" com "${legs[j].desc}".`);
    }
  }
  // Limite acumulado: o que a pessoa já tem em aberto na mesma seleção (simples ou perna de múltipla) conta junto.
  const who = apelido.trim().toLowerCase();
  const had = {};
  for (const b of bets) {
    if (b.status !== "confirmada" || String(b.apelido).trim().toLowerCase() !== who) continue;
    for (const k of new Set(b.pernas.map((p) => sideKey(p.id)))) had[k] = (had[k] || 0) + b.valor;
  }
  for (const l of legs) {
    const ja = had[sideKey(l.id)] || 0;
    const lim = maxStake(l.odd, odds.limits);
    if (ja && ja + ticket.valor > lim + 1e-9) {
      const cabe = Math.max(0, lim - ja);
      throw new BetError("limite", `Você já tem ${brl(ja)} em aberto em "${l.desc}". O limite nessa odd é ${brl(lim)}` +
        (cabe > 0 ? `, então cabem mais ${brl(cabe)}.` : ", então não cabe mais nada nessa seleção."));
    }
  }
  const out = [];
  let n = bets.length;
  for (const g of groups) {
    const odd = multiOdd(g.map((l) => l.odd));
    const lim = maxStake(odd, odds.limits);
    if (ticket.valor > lim) throw new BetError("limite", `Limite de ${brl(lim)} para odd ${odd.toFixed(2)}.`);
    n += 1;
    out.push({
      id: "B" + String(n).padStart(3, "0"), apelido, tipo: ticket.tipo === "M" ? "multipla" : "simples",
      valor: ticket.valor, odd, pernas: g.map((l) => ({ id: l.id, desc: l.desc, odd: l.odd, status: "aberta" })),
      status: "confirmada", criada_em: iso(now), liquidada_em: null, rodada: null, retorno: null, origem: "site",
    });
  }
  return out;
}

module.exports = { BetError, decodeTicket, buildBets, maxStake, multiOdd, conflict, checksum, sideKey };
