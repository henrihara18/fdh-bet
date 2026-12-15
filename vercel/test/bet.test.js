"use strict";
// node --test vercel/test
const test = require("node:test");
const assert = require("node:assert");
const { decodeTicket, buildBets, BetError, checksum } = require("../lib/bet");

function encode(tipo, valor, apelido, legs) {
  const raw = Buffer.from(["1", tipo, String(valor), apelido, legs.map((l) => `${l.id}@${l.odd.toFixed(2)}`).join(";")].join("|"), "utf8");
  return "FDH-" + raw.toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "") + "-" + checksum(raw);
}

const NOW = new Date("2026-12-16T12:00:00Z");
const sel = (id, odd, teams, groups = []) => ({ id, label: id, odd, teams, groups });
function odds(over = {}) {
  return {
    updated_at: "2026-12-16T11:50:00Z", suspended: false,
    limits: [{ max_odd: 5, max_stake: 100 }, { max_odd: 10, max_stake: 50 }, { max_odd: null, max_stake: 20 }],
    markets: [
      { title: "Vencedor", group: "A x B", open: true, closes_at: "2026-12-18T01:15:00Z", sels: [sel("ml:15:5:6:5", 1.37, [5, 6], ["g:15:5:6"]), sel("ml:15:5:6:6", 2.84, [5, 6], ["g:15:5:6"])] },
      { title: "Vencedor", group: "C x D", open: true, closes_at: "2026-12-19T22:00:00Z", sels: [sel("ml:15:3:1:3", 1.44, [3, 1], ["g:15:3:1"])] },
      { title: "Campeão", group: null, open: true, closes_at: "2026-12-18T01:15:00Z", sels: [sel("champ:5", 4.66, [5], ["lt:playoff"]), sel("champ:6", 12.34, [6], ["lt:playoff"])] },
      { title: "Já começou", group: null, open: true, closes_at: "2026-12-16T11:00:00Z", sels: [sel("pts:15:7:o:115.5", 1.88, [7])] },
    ],
    ...over,
  };
}
const fails = (fn, code) => assert.throws(fn, (e) => e instanceof BetError && e.code === code);

test("decodifica o mesmo código que o site e o Python geram", () => {
  // gerado por fdh.model.encode_ticket("M", 20, "Zé do Pão", ...)
  const t = decodeTicket(encode("M", 20, "Zé do Pão", [{ id: "hc:15:5:6:5:-26.5", odd: 1.83 }, { id: "tloser:9", odd: 2.72 }]));
  assert.deepStrictEqual(t, { tipo: "M", valor: 20, apelido: "Zé do Pão", legs: [{ id: "hc:15:5:6:5:-26.5", odd: 1.83 }, { id: "tloser:9", odd: 2.72 }] });
  // bilhete real confirmado à mão (B001)
  const real = decodeTicket("FDH-MXxNfDV8YmV0b3xleGFjdDoyLTVANS43Nzt0bG9zZXI6MTBAMi45NQ-ef27");
  assert.deepStrictEqual(real.legs, [{ id: "exact:2-5", odd: 5.77 }, { id: "tloser:10", odd: 2.95 }]);
  assert.strictEqual(real.valor, 5);
});

test("código adulterado é recusado", () => {
  const code = encode("S", 50, "x", [{ id: "champ:5", odd: 4.66 }]);
  fails(() => decodeTicket(code.slice(0, -1) + (code.endsWith("0") ? "1" : "0")), "codigo");
  fails(() => decodeTicket("qualquer coisa"), "codigo");
});

test("simples válida vira uma aposta por seleção, com o apelido do PIN", () => {
  const t = decodeTicket(encode("S", 20, "outro nome", [{ id: "ml:15:5:6:5", odd: 1.37 }, { id: "champ:6", odd: 12.34 }]));
  const out = buildBets(t, "beto", odds(), [{ id: "B001", criada_em: "2026-12-15T10:00:00Z" }], NOW);
  assert.deepStrictEqual(out.map((b) => [b.id, b.apelido, b.tipo, b.valor, b.odd, b.status]), [
    ["B002", "beto", "simples", 20, 1.37, "confirmada"], ["B003", "beto", "simples", 20, 12.34, "confirmada"]]);
  assert.strictEqual(out[0].pernas[0].desc, "A x B · Vencedor: ml:15:5:6:5");
  assert.strictEqual(out[0].criada_em, "2026-12-16T12:00:00Z");
});

test("múltipla: odd é o produto e o limite usa a odd combinada", () => {
  const legs = [{ id: "ml:15:5:6:6", odd: 2.84 }, { id: "ml:15:3:1:3", odd: 1.44 }]; // 4,09
  const out = buildBets(decodeTicket(encode("M", 100, "", legs)), "uri", odds(), [], NOW);
  assert.strictEqual(out.length, 1);
  assert.strictEqual(out[0].odd, 4.09);
  fails(() => buildBets(decodeTicket(encode("M", 100.5, "", legs)), "uri", odds(), [], NOW), "limite");
});

test("limites por faixa de odd", () => {
  const b = (valor, id, odd) => () => buildBets(decodeTicket(encode("S", valor, "", [{ id, odd }])), "x", odds(), [], NOW);
  assert.doesNotThrow(b(20, "champ:6", 12.34));
  fails(b(21, "champ:6", 12.34), "limite");
  assert.doesNotThrow(b(100, "champ:5", 4.66));
  fails(b(101, "champ:5", 4.66), "limite");
});

test("múltipla com mesmo jogo, mesmo time ou uma perna só é recusada", () => {
  const m = (legs) => () => buildBets(decodeTicket(encode("M", 5, "", legs)), "x", odds(), [], NOW);
  fails(m([{ id: "ml:15:5:6:5", odd: 1.37 }, { id: "champ:5", odd: 4.66 }]), "multipla");
  fails(m([{ id: "champ:5", odd: 4.66 }, { id: "champ:6", odd: 12.34 }]), "multipla");
  fails(m([{ id: "champ:5", odd: 4.66 }]), "multipla");
});

test("múltipla acima do máximo de pernas é recusada", () => {
  const o = odds({ max_multi_legs: 2 });
  o.markets.push({ title: "Pontos", group: null, open: true, closes_at: "2026-12-19T22:00:00Z", sels: [sel("pts:15:9:u:100.5", 1.86, [9])] });
  const legs = [{ id: "ml:15:5:6:6", odd: 2.84 }, { id: "ml:15:3:1:3", odd: 1.44 }, { id: "pts:15:9:u:100.5", odd: 1.86 }];
  fails(() => buildBets(decodeTicket(encode("M", 5, "", legs)), "x", o, [], NOW), "multipla");
  assert.doesNotThrow(() => buildBets(decodeTicket(encode("M", 5, "", legs.slice(0, 2))), "x", o, [], NOW));
  assert.doesNotThrow(() => buildBets(decodeTicket(encode("S", 5, "", legs)), "x", o, [], NOW)); // simples não tem esse teto
});

test("limite acumulado: soma o que a pessoa já tem em aberto na mesma seleção", () => {
  const old = (apelido, valor, ids, status = "confirmada") => ({ id: "B001", apelido, valor, status, criada_em: "2026-12-15T10:00:00Z", pernas: ids.map((id) => ({ id })) });
  const b = (valor, bets, who = "beto") => () => buildBets(decodeTicket(encode("S", valor, "", [{ id: "champ:5", odd: 4.66 }])), who, odds(), bets, NOW);
  assert.doesNotThrow(b(40, [old("beto", 60, ["champ:5"])]));                 // 60 + 40 = 100, no teto
  assert.throws(b(41, [old("beto", 60, ["champ:5"])]), (e) => e.code === "limite" && /cabem mais R\$ 40,00/.test(e.message));
  assert.throws(b(1, [old("Beto ", 100, ["champ:5"])]), (e) => e.code === "limite" && /não cabe mais nada/.test(e.message));
  assert.doesNotThrow(b(100, [old("uri", 100, ["champ:5"])]));                // outra pessoa não conta
  assert.doesNotThrow(b(100, [old("beto", 100, ["champ:5"], "perdeu")]));     // aposta já liquidada não conta
  assert.doesNotThrow(b(100, [old("beto", 100, ["champ:6"])]));               // outra seleção não conta
  fails(b(81, [old("beto", 20, ["champ:5", "ml:15:3:1:3"])]), "limite");      // perna de múltipla conta
  // a múltipla nova também respeita o acumulado de cada perna
  const multi = () => buildBets(decodeTicket(encode("M", 30, "", [{ id: "ml:15:5:6:6", odd: 2.84 }, { id: "ml:15:3:1:3", odd: 1.44 }])), "beto", odds(), [old("beto", 80, ["ml:15:3:1:3"])], NOW);
  fails(multi, "limite");
});

test("odd diferente da atual é recusada e informa a odd nova", () => {
  const t = decodeTicket(encode("S", 10, "", [{ id: "champ:5", odd: 7.39 }]));
  assert.throws(() => buildBets(t, "x", odds(), [], NOW), (e) => e.code === "mudou" && e.extra.changed[0].atual === 4.66 && /7\.39.*4\.66/.test(e.message));
});

test("mercado fechado, seleção inexistente e site suspenso são recusados", () => {
  const b = (id, odd, o = odds()) => () => buildBets(decodeTicket(encode("S", 10, "", [{ id, odd }])), "x", o, [], NOW);
  fails(b("pts:15:7:o:115.5", 1.88), "fechado"); // já passou do kickoff
  fails(b("pts:15:7:o:999.5", 1.88), "mudou");
  fails(b("champ:5", 4.66, odds({ suspended: true })), "suspenso");
  const closed = odds();
  closed.markets[2].open = false;
  fails(b("champ:5", 4.66, closed), "fechado");
});

test("recusa enquanto as odds não foram recalculadas depois da última aposta", () => {
  const t = decodeTicket(encode("S", 10, "", [{ id: "champ:5", odd: 4.66 }]));
  fails(() => buildBets(t, "x", odds(), [{ id: "B001", criada_em: "2026-12-16T11:55:00Z" }], NOW), "atualizando");
});
