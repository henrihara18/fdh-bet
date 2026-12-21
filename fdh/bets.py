"""FDH Bet: confirmação e liquidação de apostas (data/bets.json é a única fonte de verdade).

  python -m fdh.bets check CODIGO                 confere o bilhete contra as odds atuais (não grava)
  python -m fdh.bets confirm CODIGO [--odds atual|bilhete] [--apelido NOME]
  python -m fdh.bets mk --tipo S|M --valor 20 --apelido NOME SEL_ID [SEL_ID ...]   gera um código com as odds atuais
  python -m fdh.bets settle                       liquida o que já tem resultado e mostra o resumo
  python -m fdh.bets placar                       lucro/prejuízo por pessoa e da casa
  python -m fdh.bets cancel ID                    marca uma aposta como cancelada (nunca apaga)
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import model

ROOT = Path(__file__).resolve().parent.parent
BETS = ROOT / "data/bets.json"


def _load(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def _save_bets(data):
    BETS.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def current_selections(odds):
    out = {}
    for m in odds["markets"]:
        for s in m["sels"]:
            desc = " · ".join(x for x in (m["group"], m["title"]) if x) + ": " + s["label"]
            out[s["id"]] = {"odd": s["odd"], "open": m["open"] and _now() < m["closes_at"], "desc": desc}
    return out


def check(ticket, odds, cfg):
    """Retorna (erros, mudanças de odd, pernas com descrição)."""
    cur = current_selections(odds)
    errs, changes, legs = [], [], []
    for leg in ticket["legs"]:
        c = cur.get(leg["id"])
        if c is None:
            alt = [k for k in cur if model.side_key(k) == model.side_key(leg["id"])]
            errs.append(f"{leg['id']}: seleção não está mais disponível" + (f" (a linha mudou; agora é {alt[0]} @ {cur[alt[0]]['odd']:.2f})" if alt else "") + ".")
            continue
        if not c["open"]:
            errs.append(f"{c['desc']}: mercado fechado.")
        if abs(c["odd"] - leg["odd"]) > 1e-9:
            changes.append({"id": leg["id"], "desc": c["desc"], "bilhete": leg["odd"], "atual": c["odd"]})
        legs.append({"id": leg["id"], "desc": c["desc"], "bilhete": leg["odd"], "atual": c["odd"]})
    return errs, changes, legs


def confirm(ticket, which, odds, cfg, data):
    """Grava a(s) aposta(s). which = 'atual' ou 'bilhete' (qual odd vale)."""
    errs, changes, legs = check(ticket, odds, cfg)
    final = [{"id": l["id"], "odd": l[which]} for l in legs]
    prior = model.open_stake_by_side(data["bets"], ticket["apelido"])
    errs += model.validate_ticket(ticket["tipo"], final, ticket["valor"], cfg, prior) if not errs else []
    if errs:
        return errs, []
    groups = [legs] if ticket["tipo"] == "M" else [[l] for l in legs]
    new = []
    for g in groups:
        pernas = [{"id": l["id"], "desc": l["desc"], "odd": l[which], "status": "aberta"} for l in g]
        bet = {"id": f"B{len(data['bets']) + 1:03d}", "apelido": ticket["apelido"],
               "tipo": "multipla" if ticket["tipo"] == "M" else "simples", "valor": ticket["valor"],
               "odd": model.multi_odd([p["odd"] for p in pernas]), "pernas": pernas, "status": "confirmada",
               "criada_em": _now(), "liquidada_em": None, "rodada": None, "retorno": None}
        data["bets"].append(bet)
        new.append(bet)
    return [], new


def placar(bets):
    """{apelido: {'apostado', 'retorno', 'lucro', 'abertas'}} e o total da casa."""
    tab = {}
    for b in bets:
        t = tab.setdefault(b["apelido"], {"apostado": 0.0, "retorno": 0.0, "lucro": 0.0, "abertas": 0.0})
        if b["status"] == "confirmada":
            t["abertas"] += b["valor"]
        elif b["status"] in ("ganhou", "perdeu"):
            t["apostado"] += b["valor"]
            t["retorno"] += b["retorno"]
            t["lucro"] += b["retorno"] - b["valor"]
    return tab, 0.0 - sum(t["lucro"] for t in tab.values()) or 0.0


def brl(x):
    return f"R$ {x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def print_bet(b):
    print(f"  {b['id']} | {b['apelido']} | {b['tipo']} | {brl(b['valor'])} @ {b['odd']:.2f} | {b['status']}"
          + (f" | retorno {brl(b['retorno'])}" if b["retorno"] is not None else ""))
    for p in b["pernas"]:
        print(f"       - {p['desc']} @ {p['odd']:.2f} [{p['status']}]")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fdh.bets")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "confirm"):
        p = sub.add_parser(name)
        p.add_argument("code")
        p.add_argument("--apelido")
        if name == "confirm":
            p.add_argument("--odds", choices=["atual", "bilhete"], default=None)
    p = sub.add_parser("mk")
    p.add_argument("--tipo", choices=["S", "M"], required=True)
    p.add_argument("--valor", type=float, required=True)
    p.add_argument("--apelido", required=True)
    p.add_argument("sels", nargs="+")
    sub.add_parser("settle")
    sub.add_parser("placar")
    p = sub.add_parser("cancel")
    p.add_argument("id")
    a = ap.parse_args(argv)

    cfg, odds, data = _load("config.json"), _load("data/odds.json"), _load("data/bets.json")

    if a.cmd == "mk":
        cur = current_selections(odds)
        missing = [s for s in a.sels if s not in cur]
        if missing:
            sys.exit(f"Seleções inexistentes: {missing}")
        print(model.encode_ticket(a.tipo, a.valor, a.apelido, [{"id": s, "odd": cur[s]["odd"]} for s in a.sels]))
        return

    if a.cmd in ("check", "confirm"):
        t = model.decode_ticket(a.code)
        if a.apelido:
            t["apelido"] = a.apelido
        errs, changes, legs = check(t, odds, cfg)
        tipo = "múltipla" if t["tipo"] == "M" else "simples"
        print(f"Bilhete de {t['apelido'] or '(sem apelido)'}: {tipo}, {brl(t['valor'])}" + (" em cada seleção" if t["tipo"] == "S" and len(legs) > 1 else ""))
        for l in legs:
            mark = "" if l["bilhete"] == l["atual"] else f"   <-- ODD MUDOU: bilhete {l['bilhete']:.2f}, atual {l['atual']:.2f}"
            print(f"  - {l['desc']} @ {l['bilhete']:.2f}{mark}")
        if t["tipo"] == "M" and legs:
            print(f"  odd da múltipla: bilhete {model.multi_odd([l['bilhete'] for l in legs]):.2f} | atual {model.multi_odd([l['atual'] for l in legs]):.2f}")
        if not errs:
            for w in ("bilhete", "atual"):
                e = model.validate_ticket(t["tipo"], [{"id": l["id"], "odd": l[w]} for l in legs], t["valor"], cfg,
                                          model.open_stake_by_side(data["bets"], t["apelido"]))
                for x in e:
                    print(f"  ERRO (odd do {w}): {x}" if w == "bilhete" else f"  ERRO (odd {w}): {x}")
        for e in errs:
            print("  ERRO:", e)
        if a.cmd == "check":
            sys.exit(1 if errs else 0)
        if not t["apelido"]:
            sys.exit("Falta o apelido (use --apelido).")
        if changes and not a.odds:
            sys.exit("A odd mudou desde o bilhete. Rode de novo com --odds atual ou --odds bilhete.")
        errs, new = confirm(t, a.odds or "atual", odds, cfg, data)
        if errs:
            for e in errs:
                print("  ERRO:", e)
            sys.exit("Aposta NÃO gravada.")
        _save_bets(data)
        print("Gravado em data/bets.json:")
        for b in new:
            print_bet(b)
        return

    if a.cmd == "settle":
        weeks = [int(w) for w in odds["facts"]["scores"]]
        if odds["facts"].get("partial"):
            weeks.append(int(odds["facts"]["partial"]["week"]))
        rodada = max(weeks) if weeks else None
        done = []
        for b in data["bets"]:
            if model.settle_bet(b, odds["facts"], odds["seeds"]):
                b["liquidada_em"], b["rodada"] = _now(), rodada
                done.append(b)
        _save_bets(data)
        print(f"{len(done)} aposta(s) liquidada(s)" + (f" (rodada: semana {rodada})" if rodada else "") + ".")
        for b in done:
            print_bet(b)
        resumo = {}
        for b in done:
            if b["status"] in ("ganhou", "perdeu"):
                resumo[b["apelido"]] = resumo.get(b["apelido"], 0.0) + b["retorno"] - b["valor"]
        if resumo:
            print("\nResultado desta liquidação:")
            for k, v in sorted(resumo.items(), key=lambda kv: -kv[1]):
                print(f"  {k:<20} {'+' if v >= 0 else '-'}{brl(abs(v))}")
            print(f"  {'CASA':<20} {'+' if -sum(resumo.values()) >= 0 else '-'}{brl(abs(sum(resumo.values())))}")
        return

    if a.cmd == "placar":
        tab, casa = placar(data["bets"])
        for k, t in sorted(tab.items(), key=lambda kv: -kv[1]["lucro"]):
            print(f"  {k:<20} apostado {brl(t['apostado'])} | retorno {brl(t['retorno'])} | lucro {brl(t['lucro'])} | em aberto {brl(t['abertas'])}")
        print(f"  {'CASA':<20} lucro {brl(casa)}")
        return

    if a.cmd == "cancel":
        b = next((b for b in data["bets"] if b["id"] == a.id), None)
        if not b or b["status"] != "confirmada":
            sys.exit("Aposta não encontrada ou já liquidada.")
        b["status"], b["liquidada_em"] = "cancelada", _now()
        _save_bets(data)
        print_bet(b)


if __name__ == "__main__":
    main()
