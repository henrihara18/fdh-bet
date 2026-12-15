"use strict";
// POST /api/bet  { code: "FDH-...", pin: "123456" }
// Valida o bilhete contra data/odds.json do repositório e grava em data/bets.json (commit pela API do GitHub).
// O commit dispara a Action, que reprecifica e publica.
//
// Variáveis de ambiente (painel da Vercel):
//   GH_TOKEN      token fine-grained do GitHub com "Contents: Read and write" só neste repositório
//   GH_REPO       ex.: henrihara18/fdh-bet
//   PINS          JSON {"pin": "apelido", ...}, ex.: {"482913": "beto", "771204": "uri"}
//   ALLOW_ORIGIN  ex.: https://henrihara18.github.io

const { BetError, decodeTicket, buildBets } = require("../lib/bet");

const API = "https://api.github.com";

async function gh(path, opts = {}) {
  const res = await fetch(`${API}/repos/${process.env.GH_REPO}/${path}`, {
    ...opts,
    headers: {
      Authorization: `Bearer ${process.env.GH_TOKEN}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "fdh-bet",
      ...(opts.headers || {}),
    },
  });
  return res;
}

async function readJson(path) {
  const res = await gh(`contents/${path}?ref=main`);
  if (!res.ok) throw new Error(`GitHub ${res.status} ao ler ${path}`);
  const body = await res.json();
  // arquivos acima de 1 MB vêm sem conteúdo; aí busca pelo blob
  let b64 = body.content;
  if (!b64) {
    const blob = await gh(`git/blobs/${body.sha}`);
    b64 = (await blob.json()).content;
  }
  return { sha: body.sha, data: JSON.parse(Buffer.from(b64, "base64").toString("utf8")) };
}

module.exports = async (req, res) => {
  res.setHeader("Access-Control-Allow-Origin", process.env.ALLOW_ORIGIN || "*");
  res.setHeader("Access-Control-Allow-Methods", "POST, OPTIONS");
  res.setHeader("Access-Control-Allow-Headers", "Content-Type");
  if (req.method === "OPTIONS") return res.status(204).end();
  if (req.method !== "POST") return res.status(405).json({ ok: false, erro: "Use POST." });
  if (!process.env.GH_TOKEN || !process.env.GH_REPO || !process.env.PINS) {
    return res.status(500).json({ ok: false, erro: "Servidor sem configuração (GH_TOKEN, GH_REPO, PINS)." });
  }

  try {
    const body = typeof req.body === "string" ? JSON.parse(req.body || "{}") : req.body || {};
    const pins = JSON.parse(process.env.PINS);
    const apelido = pins[String(body.pin || "").trim()];
    if (!apelido) throw new BetError("pin", "PIN incorreto.");
    const ticket = decodeTicket(body.code);

    for (let attempt = 0; attempt < 3; attempt++) {
      const [odds, bets] = await Promise.all([readJson("data/odds.json"), readJson("data/bets.json")]);
      const novas = buildBets(ticket, apelido, odds.data, bets.data.bets, new Date());
      bets.data.bets.push(...novas);
      const put = await gh("contents/data/bets.json", {
        method: "PUT",
        body: JSON.stringify({
          message: `Aposta ${novas.map((b) => b.id).join(", ")} pelo site (${apelido})`,
          content: Buffer.from(JSON.stringify(bets.data, null, 1) + "\n", "utf8").toString("base64"),
          sha: bets.sha,
          branch: "main",
        }),
      });
      if (put.ok) return res.status(200).json({ ok: true, apelido, apostas: novas });
      if (put.status !== 409 && put.status !== 422) throw new Error(`GitHub ${put.status} ao gravar`);
      // outra aposta entrou no mesmo instante: lê de novo e tenta outra vez
    }
    throw new BetError("atualizando", "Muita gente apostando ao mesmo tempo. Tente de novo.");
  } catch (e) {
    if (e instanceof BetError) return res.status(e.code === "pin" ? 401 : 409).json({ ok: false, motivo: e.code, erro: e.message, ...e.extra });
    console.error(e);
    return res.status(500).json({ ok: false, erro: "Erro interno ao gravar a aposta. Avise o Henri." });
  }
};
