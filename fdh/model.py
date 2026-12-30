"""FDH Bet: lógica pura (sem rede). Chaves, simulação, preços, limites, código e liquidação."""
from __future__ import annotations

import base64
from math import floor, prod

import numpy as np

ALL = "*"


# ---------------------------------------------------------------- chaves

def normalize_bracket(raw):
    """Converte o formato do Sleeper (/winners_bracket) para uma lista de jogos.

    Cada jogo: {m, r, p, t1, t2, f1, f2}; f1/f2 = ('w'|'l', m) quando a vaga vem de outro jogo.
    O Sleeper às vezes deixa a vaga do time que folgou sem `t2_from`; nesse caso ela é
    preenchida com o vencedor do jogo da rodada anterior que ninguém referencia.
    """
    out = []
    for g in sorted(raw, key=lambda g: (g["r"], g["m"])):
        m = {"m": g["m"], "r": g["r"], "p": g.get("p"), "t1": g.get("t1"), "t2": g.get("t2"), "f1": None, "f2": None}
        for i in ("1", "2"):
            src = g.get(f"t{i}_from")
            if src:
                kind, ref = next(iter(src.items()))
                m["f" + i] = (kind, ref)
        out.append(m)
    used = {f for m in out for f in (m["f1"], m["f2"]) if f}
    for m in out:
        for i in ("1", "2"):
            if m["t" + i] is None and m["f" + i] is None:
                cand = [x["m"] for x in out if x["r"] == m["r"] - 1 and ("w", x["m"]) not in used]
                if cand:
                    m["f" + i] = ("w", cand[0])
                    used.add(m["f" + i])
    # se o Sleeper já preencheu t1/t2 de um jogo com origem, mantemos a origem (recalculamos pelos placares)
    for m in out:
        for i in ("1", "2"):
            if m["f" + i]:
                m["t" + i] = None
    return out


def toilet_bracket(seed_to_rid):
    """Regra da liga: 6º x 7º; perdedor pega o 10º; 8º x 9º; avança quem PERDE; perdedor da final paga."""
    s = seed_to_rid
    return [
        {"m": 1, "r": 1, "p": None, "t1": s[6], "t2": s[7], "f1": None, "f2": None},
        {"m": 2, "r": 2, "p": None, "t1": s[10], "t2": None, "f1": None, "f2": ("l", 1)},
        {"m": 3, "r": 2, "p": None, "t1": s[8], "t2": s[9], "f1": None, "f2": None},
        {"m": 4, "r": 3, "p": 1, "t1": None, "t2": None, "f1": ("l", 2), "f2": ("l", 3)},
    ]


def simulate_bracket(matches, S, col):
    """S: array (N, rodadas, times). col: roster_id -> coluna. Retorna m -> dict(a, b, w, l) de arrays."""
    n = S.shape[0]
    idx = np.arange(n)
    cmap = np.zeros(max(col) + 1, dtype=np.int64)
    for rid, c in col.items():
        cmap[rid] = c
    res = {}
    for g in sorted(matches, key=lambda g: (g["r"], g["m"])):
        sides = []
        for i in ("1", "2"):
            if g["f" + i]:
                kind, ref = g["f" + i]
                sides.append(res[ref][kind])
            else:
                sides.append(np.full(n, g["t" + i], dtype=np.int64))
        a, b = sides
        sa = S[idx, g["r"] - 1, cmap[a]]
        sb = S[idx, g["r"] - 1, cmap[b]]
        a_wins = sa >= sb
        res[g["m"]] = {"a": a, "b": b, "w": np.where(a_wins, a, b), "l": np.where(a_wins, b, a), "sa": sa, "sb": sb}
    return res


def resolve_bracket(matches, scores_by_round):
    """Versão determinística: scores_by_round {r: {rid: pts}} só das rodadas encerradas."""
    res = {}
    for g in sorted(matches, key=lambda g: (g["r"], g["m"])):
        sides = []
        for i in ("1", "2"):
            if g["f" + i]:
                kind, ref = g["f" + i]
                sides.append(res[ref][kind])
            else:
                sides.append(g["t" + i])
        a, b = sides
        w = l = None
        sc = scores_by_round.get(g["r"])
        if sc is not None and a is not None and b is not None and a in sc and b in sc:
            w, l = (a, b) if sc[a] >= sc[b] else (b, a)
        res[g["m"]] = {"a": a, "b": b, "w": w, "l": l, "r": g["r"], "p": g["p"]}
    return res


def final_match(matches, p=1):
    last = max(g["r"] for g in matches)
    return next(g["m"] for g in matches if g["r"] == last and g["p"] == p)


# ---------------------------------------------------------------- médias

def shrunk_means(points_by_team, shrink_weeks):
    """points_by_team {rid: [pts por semana]}. Média puxada `shrink_weeks` semanas para a média da liga."""
    allp = [p for v in points_by_team.values() for p in v]
    league = sum(allp) / len(allp)
    return {rid: (sum(v) + shrink_weeks * league) / (len(v) + shrink_weeks) for rid, v in points_by_team.items()}


FLEX = {"FLEX": ("RB", "WR", "TE"), "SUPER_FLEX": ("QB", "RB", "WR", "TE"), "WRRB_FLEX": ("RB", "WR"), "REC_FLEX": ("WR", "TE")}


def best_lineup(players, slots):
    """players: [(id, posição, pontos)]. Melhor escalação: primeiro as vagas fixas, depois os flex."""
    left = sorted(players, key=lambda p: -p[2])
    chosen = []
    for want in [(s,) for s in slots if s not in FLEX] + [FLEX[s] for s in slots if s in FLEX]:
        pick = next((p for p in left if p[1] in want), None)
        if pick:
            left.remove(pick)
            chosen.append(pick[0])
    return chosen


def week_outlook(players, starters, slots):
    """Semana em andamento. players: {id: {'pos', 'proj', 'real', 'played'}}; starters na ordem das vagas.

    Quem já jogou (ou está jogando) fica travado: titular conta com os pontos reais, reserva não entra mais.
    As vagas que sobram são preenchidas pela melhor escalação possível entre quem ainda não jogou.
    share = fração do time que ainda está em jogo (pela projeção), usada para a média e para o desvio.
    """
    locked = {i: pid for i, pid in enumerate(starters[:len(slots)]) if pid in players and players[pid]["played"]}
    free = [s for i, s in enumerate(slots) if i not in locked]
    rest = best_lineup([(pid, p["pos"], p["proj"]) for pid, p in players.items() if not p["played"]], free)
    done = sum(players[pid]["real"] for pid in locked.values())
    rest_proj = sum(players[pid]["proj"] for pid in rest)
    locked_proj = sum(players[pid]["proj"] for pid in locked.values())
    if not locked:
        share = 1.0
    elif not free:
        share = 0.0
    elif locked_proj > 0 and rest_proj > 0:
        share = rest_proj / (rest_proj + locked_proj)
    else:
        share = len(free) / len(slots)
    return {"locked": list(locked.values()), "rest": rest, "done": done, "rest_proj": rest_proj, "share": share}


def score_stats(stats, scoring):
    return sum(v * scoring.get(k, 0.0) for k, v in stats.items() if isinstance(v, (int, float)))


# ---------------------------------------------------------------- preços

def half_line(x):
    """Linha .5 mais próxima de x (nunca negativa)."""
    return max(0.5, round(x - 0.5) + 0.5)


def fmt(x):
    s = f"{x:.1f}" if abs(x * 10 - round(x * 10)) < 1e-9 and round(x, 1) != round(x) else f"{x:g}"
    return s.replace(".", ",")


def margin_for(market_kind, cfg):
    return cfg["margin"]["by_market"].get(market_kind, cfg["margin"]["default"])


def to_odd(q, cfg):
    """q = probabilidade implícita (já com margem)."""
    if q <= 0:
        return cfg["odds"]["max"]
    # arredonda sempre para baixo, para o arredondamento nunca comer a margem
    return min(cfg["odds"]["max"], max(cfg["odds"]["min"], floor(100.0 / q + 1e-9) / 100))


def side_key(sel_id):
    """Chave da seleção sem a linha, para somar exposição mesmo quando a linha anda."""
    p = sel_id.split(":")
    if p[0] in ("hc", "tot"):
        return ":".join(p[:5])
    if p[0] == "pts":
        return ":".join(p[:4])
    return sel_id


def exposure_by_side(bets):
    """Soma de (valor x odd travada) por seleção, só apostas ainda em aberto; inclui pernas de múltiplas."""
    exp = {}
    for b in bets:
        if b["status"] != "confirmada":
            continue
        for leg in b["pernas"]:
            k = side_key(leg["id"])
            exp[k] = exp.get(k, 0.0) + b["valor"] * leg["odd"]
    return exp


def adjust_for_exposure(qs, exps, cfg):
    """Move a probabilidade implícita das seleções mais expostas; a soma nunca cai abaixo da original."""
    e = cfg["exposure"]
    n = len(qs)
    if n == 0 or not any(exps):
        return list(qs)
    tot = sum(exps)
    out = []
    for q, x in zip(qs, exps):
        net = x - ((tot - x) / (n - 1) if n > 1 else 0.0)
        shift = max(-e["cap_prob"], min(e["cap_prob"], net / e["step_reais"] * e["step_prob"]))
        out.append(min(0.99, max(0.01, q + shift)))
    # se os tetos/pisos comeram margem, devolve a diferença nas seleções que ainda têm folga
    for _ in range(5):
        gap = sum(qs) - sum(out)
        free = [i for i, q in enumerate(out) if q < 0.99]
        if gap <= 1e-12 or not free:
            break
        base = sum(out[i] for i in free)
        out = [min(0.99, q + gap * q / base) if i in free else q for i, q in enumerate(out)]
    return out


def price_market(market, exposures, cfg):
    """market['sels'] com 'p' (probabilidade real). Preenche 'odd' em cada seleção."""
    mg = margin_for(market["kind"], cfg)
    qs = [s["p"] * mg for s in market["sels"]]
    xs = [exposures.get(side_key(s["id"]), 0.0) for s in market["sels"]]
    for s, q in zip(market["sels"], adjust_for_exposure(qs, xs, cfg)):
        s["odd"] = to_odd(q, cfg)
    return market


# ---------------------------------------------------------------- mercados

ROUND_NAMES_P = {1: "playoff, 1ª rodada", 2: "playoff, semifinal"}
ROUND_NAMES_T = {1: "toilet, 1ª rodada: quem perde segue na chave", 2: "toilet, semi: quem perde vai à final",
                 3: "toilet, final: quem perde paga a prenda"}


def sel_info(sel_id):
    """Times e grupos de correlação de uma seleção, a partir do id."""
    p = sel_id.split(":")
    k = p[0]
    if k in ("ml", "hc", "tot", "mg"):
        return {"teams": [int(p[2]), int(p[3])], "groups": [f"g:{p[1]}:{p[2]}:{p[3]}"]}
    if k == "pts":
        return {"teams": [int(p[2])], "groups": []}
    if k in ("hi", "lo"):
        return {"teams": [int(p[2])], "groups": [f"{k}:{p[1]}"]}
    if k in ("champ", "final", "third"):
        return {"teams": [int(p[1])], "groups": ["lt:playoff"]}
    if k == "exact":
        return {"teams": [int(x) for x in p[1].split("-")], "groups": ["lt:playoff"]}
    if k in ("tloser", "tfinal"):
        return {"teams": [int(p[1])], "groups": ["lt:toilet"]}
    if k == "texact":
        return {"teams": [int(x) for x in p[1].split("-")], "groups": ["lt:toilet"]}
    return {"teams": [ALL], "groups": []}


def conflict(id_a, id_b):
    """Duas seleções não podem ir na mesma múltipla se dividem jogo, time ou mercado de longo prazo."""
    a, b = sel_info(id_a), sel_info(id_b)
    if ALL in a["teams"] or ALL in b["teams"]:
        return True
    return bool(set(a["teams"]) & set(b["teams"]) or set(a["groups"]) & set(b["groups"]))


def _sel(sel_id, label, p):
    return {"id": sel_id, "label": label, "p": float(p), **sel_info(sel_id)}


def build_markets(ctx, cfg):
    """Monta todos os mercados com probabilidades reais (ainda sem odd).

    ctx: week, start_week, names, seeds (rid->seed), S, col, pm/tm (matches), psim/tsim (simulate_bracket),
         closes {'week': iso, 'team': {rid: iso}}.
    """
    w = ctx["week"]
    r = w - ctx["start_week"] + 1
    names, S, col = ctx["names"], ctx["S"], ctx["col"]
    Sw = S[:, r - 1, :]
    week_close = ctx["closes"]["week"]
    team_close = ctx["closes"]["team"]
    rids = sorted(col, key=lambda x: ctx["seeds"][x])
    markets = []

    # Na última semana, campeão, 3º lugar e prenda são o mesmo que o "Vencedor" de cada jogo: saem para não duplicar.
    last = w == ctx["start_week"] + max(g["r"] for g in ctx["pm"]) - 1
    dup = {"champ", "final", "third", "exact", "tloser", "tfinal", "texact"} if last else set()

    def add(mid, kind, section, title, sels, closes, group=None, note=None):
        if kind in dup or (last and mid in ("sp:champ_seed12", "sp:champ_r1")):
            return
        sels = [s for s in sels if 0.0 < s["p"] < 1.0]
        if sels:
            markets.append({"id": mid, "kind": kind, "section": section, "title": title, "group": group,
                            "note": note, "closes_at": closes, "sels": sels})

    # ---- jogos da semana
    sec = f"Semana {w}: jogos"
    games = []
    for matches, sim, is_toilet in ((ctx["pm"], ctx["psim"], False), (ctx["tm"], ctx["tsim"], True)):
        for g in matches:
            if g["r"] != r:
                continue
            a, b = int(sim[g["m"]]["a"][0]), int(sim[g["m"]]["b"][0])
            if is_toilet:
                note = ROUND_NAMES_T[g["r"]]
            elif g["p"] == 1:
                note = "playoff, final"
            elif g["p"] == 3:
                note = "playoff, disputa de 3º lugar"
            else:
                note = ROUND_NAMES_P.get(g["r"], "playoff")
            games.append((a, b, note, is_toilet))
    # A partir de `active_from`, time eliminado (sem jogo na rodada) não entra em mercado nenhum da semana.
    restrict = w >= (ctx.get("active_from") or 10 ** 9)
    playing = {t for a, b, _, _ in games for t in (a, b)}
    act = [t for t in rids if t in playing] if restrict else list(rids)
    Sa = Sw[:, [col[t] for t in act]]
    for a, b, note, _ in games:
        sa, sb = Sw[:, col[a]], Sw[:, col[b]]
        d = sa - sb
        gk = f"{w}:{a}:{b}"
        grp = f"{names[a]} x {names[b]}"
        cl = min(team_close[a], team_close[b])
        add(f"ml:{gk}", "ml", sec, "Vencedor", [
            _sel(f"ml:{gk}:{a}", names[a], (d > 0).mean()),
            _sel(f"ml:{gk}:{b}", names[b], (d < 0).mean())], cl, grp, note)
        md = float(d.mean())
        fav, dog, df = (a, b, d) if md >= 0 else (b, a, -d)
        line = half_line(abs(md))
        add(f"hc:{gk}", "hc", sec, "Handicap", [
            _sel(f"hc:{gk}:{fav}:-{line}", f"{names[fav]} −{fmt(line)}", (df > line).mean()),
            _sel(f"hc:{gk}:{dog}:+{line}", f"{names[dog]} +{fmt(line)}", (df < line).mean())], cl, grp, note)
        t = sa + sb
        tl = half_line(float(t.mean()))
        add(f"tot:{gk}", "tot", sec, "Total de pontos", [
            _sel(f"tot:{gk}:o:{tl}", f"Over {fmt(tl)}", (t > tl).mean()),
            _sel(f"tot:{gk}:u:{tl}", f"Under {fmt(tl)}", (t < tl).mean())], cl, grp, note)
        ad = np.abs(d)
        sels = []
        for lo, hi in cfg["margin_bands"]:
            if hi is None:
                sels.append(_sel(f"mg:{gk}:{lo}-", f"Mais de {lo}", (ad >= lo).mean()))
            else:
                lab = f"Até {hi}" if lo == 0 else f"De {lo} a {hi}"
                sels.append(_sel(f"mg:{gk}:{lo}-{hi}", lab, ((ad >= lo) & (ad < hi)).mean()))
        add(f"mg:{gk}", "mg", sec, "Margem de vitória (pontos)", sels, cl, grp, note)

    # ---- pontos por time
    sec = f"Semana {w}: pontos por time"
    for t in act:
        x = Sw[:, col[t]]
        line = half_line(float(x.mean()))
        add(f"pts:{w}:{t}", "pts", sec, names[t], [
            _sel(f"pts:{w}:{t}:o:{line}", f"Over {fmt(line)}", (x > line).mean()),
            _sel(f"pts:{w}:{t}:u:{line}", f"Under {fmt(line)}", (x < line).mean())], team_close[t])

    # ---- maior e menor placar
    sec = f"Semana {w}: maior e menor placar"
    hi_counts = np.bincount(Sa.argmax(axis=1), minlength=len(act)) / len(Sa)
    lo_counts = np.bincount(Sa.argmin(axis=1), minlength=len(act)) / len(Sa)
    add(f"hi:{w}", "hi", sec, f"Maior placar da rodada (entre os {len(act)} times{' que ainda jogam' if restrict else ''})",
        [_sel(f"hi:{w}:{t}", names[t], hi_counts[i]) for i, t in enumerate(act)], week_close)
    add(f"lo:{w}", "lo", sec, f"Menor placar da rodada (entre os {len(act)} times{' que ainda jogam' if restrict else ''})",
        [_sel(f"lo:{w}:{t}", names[t], lo_counts[i]) for i, t in enumerate(act)], week_close)

    # ---- longo prazo: playoffs
    sec = "Playoffs: longo prazo"
    fm = ctx["psim"][final_match(ctx["pm"], 1)]
    third = ctx["psim"][final_match(ctx["pm"], 3)]["w"]
    prids = [t for t in rids if ctx["seeds"][t] <= ctx["n_playoff"]]
    add("champ", "champ", sec, "Campeão", [_sel(f"champ:{t}", names[t], (fm["w"] == t).mean()) for t in prids], week_close)
    add("final", "final", sec, "Chegar na final",
        [_sel(f"final:{t}", names[t], ((fm["a"] == t) | (fm["b"] == t)).mean()) for t in prids], week_close)
    add("third", "third", sec, "Terminar em 3º", [_sel(f"third:{t}", names[t], (third == t).mean()) for t in prids], week_close)
    sels = []
    for i, x in enumerate(prids):
        for y in prids[i + 1:]:
            p = (((fm["a"] == x) & (fm["b"] == y)) | ((fm["a"] == y) & (fm["b"] == x))).mean()
            lo_, hi_ = sorted((x, y))
            sels.append(_sel(f"exact:{lo_}-{hi_}", f"{names[x]} x {names[y]}", p))
    sels.sort(key=lambda s: -s["p"])
    add("exact", "exact", sec, "Final exata", sels, week_close)

    # ---- longo prazo: toilet
    sec = "Toilet bowl: longo prazo"
    tf = ctx["tsim"][final_match(ctx["tm"], 1)]
    trids = [t for t in rids if ctx["seeds"][t] > ctx["n_playoff"]]
    add("tloser", "tloser", sec, "Perde o toilet (paga a prenda)",
        [_sel(f"tloser:{t}", names[t], (tf["l"] == t).mean()) for t in trids], week_close)
    add("tfinal", "tfinal", sec, "Chega na final do toilet",
        [_sel(f"tfinal:{t}", names[t], ((tf["a"] == t) | (tf["b"] == t)).mean()) for t in trids], week_close)

    sels = []
    for i, x in enumerate(trids):
        for y in trids[i + 1:]:
            p = (((tf["a"] == x) & (tf["b"] == y)) | ((tf["a"] == y) & (tf["b"] == x))).mean()
            lo_, hi_ = sorted((x, y))
            sels.append(_sel(f"texact:{lo_}-{hi_}", f"{names[x]} x {names[y]}", p))
    sels.sort(key=lambda s: -s["p"])
    add("texact", "texact", sec, "Final exata do toilet", sels, week_close)

    # ---- especiais
    sec = "Especiais"
    sp = cfg["specials"]

    def yn(key, title, p):
        add(f"sp:{key}", "sp", sec, title, [_sel(f"sp:{key}:y", "Sim", p), _sel(f"sp:{key}:n", "Não", 1 - p)], week_close)

    mx, mn = Sa.max(axis=1), Sa.min(axis=1)
    quem = f"Algum dos {len(act)} times que ainda jogam" if restrict else "Algum time"
    for x in sp["any_ge"]:
        yn(f"any_ge:{w}:{x}", f"{quem} faz {x}+ na semana {w}", (mx >= x).mean())
    for x in sp["any_lt"]:
        yn(f"any_lt:{w}:{x}", f"{quem} faz menos de {x} na semana {w}", (mn < x).mean())
    pt = [t for a, b, _, tl in games if not tl for t in (a, b)]
    tt = [t for a, b, _, tl in games if tl for t in (a, b)]
    if pt and tt:
        p = (Sw[:, [col[t] for t in tt]].max(axis=1) > Sw[:, [col[t] for t in pt]].max(axis=1)).mean()
        yn(f"toilet_gt_playoff:{w}", f"Maior placar entre os jogos do toilet supera o maior entre os jogos do playoff (semana {w})", p)
    seed12 = [t for t in prids if ctx["seeds"][t] <= 2]
    yn("champ_seed12", "Campeão é seed 1 ou 2 (" + " ou ".join(names[t] for t in seed12) + ")", np.isin(fm["w"], seed12).mean())
    r1 = [t for g in ctx["pm"] if g["r"] == 1 for t in (g["t1"], g["t2"]) if t]
    if r1:
        yn("champ_r1", "Campeão sai da 1ª rodada (" + " ou ".join(names[t] for t in r1) + ")", np.isin(fm["w"], r1).mean())
    x = sp["final_margin_lt"]
    yn(f"final_margin_lt:{x}", f"Final decidida por menos de {x} pontos", (np.abs(fm["sa"] - fm["sb"]) < x).mean())
    x = sp["champ_final_ge"]
    yn(f"champ_final_ge:{x}", f"Campeão faz {x}+ na final", (np.maximum(fm["sa"], fm["sb"]) >= x).mean())
    x = sp["tloser_final_lt"]
    yn(f"tloser_final_lt:{x}", f"Perdedor do toilet faz menos de {x} na final", (np.minimum(tf["sa"], tf["sb"]) < x).mean())
    return markets


# ---------------------------------------------------------------- apostas em aberto: como estão hoje

def sel_mask(ctx, sid):
    """Em quais simulações a seleção bate (vetor booleano), na linha exata do id. None se não dá para simular."""
    S, col, start = ctx["S"], ctx["col"], ctx["start_week"]
    p = sid.split(":")
    k = p[0]

    def sc(w, t):
        r = int(w) - start
        if not 0 <= r < S.shape[1]:
            raise KeyError(w)
        return S[:, r, col[int(t)]]

    def week(w):
        """Placares da semana, só dos times que contam para maior/menor placar e especiais."""
        r = int(w) - start
        if not 0 <= r < S.shape[1]:
            raise KeyError(w)
        if int(w) < (ctx.get("active_from") or 10 ** 9):
            return S[:, r, :], dict(col)
        act = sorted({int(sim[g["m"]][s][0]) for ms, sim in ((ctx["pm"], ctx["psim"]), (ctx["tm"], ctx["tsim"]))
                      for g in ms if g["r"] == r + 1 for s in ("a", "b")})
        return S[:, r, [col[t] for t in act]], {t: i for i, t in enumerate(act)}

    def pair(a, b, x, y):
        return ((a == x) & (b == y)) | ((a == y) & (b == x))

    try:
        if k in ("ml", "hc", "tot", "mg"):
            a, b = int(p[2]), int(p[3])
            sa, sb = sc(p[1], a), sc(p[1], b)
            if k == "ml":
                return (sa > sb) if int(p[4]) == a else (sb > sa)
            if k == "hc":
                d = sa - sb if int(p[4]) == a else sb - sa
                return d + float(p[5]) > 0
            if k == "tot":
                return (sa + sb > float(p[5])) if p[4] == "o" else (sa + sb < float(p[5]))
            lo, hi = p[4].split("-")
            ad = np.abs(sa - sb)
            return (ad >= float(lo)) & (ad < float(hi)) if hi else ad >= float(lo)
        if k == "pts":
            x = sc(p[1], p[2])
            return x > float(p[4]) if p[3] == "o" else x < float(p[4])
        if k in ("hi", "lo"):
            W, wcol = week(p[1])
            return (W.argmax(axis=1) if k == "hi" else W.argmin(axis=1)) == wcol[int(p[2])]
        fm = ctx["psim"][final_match(ctx["pm"], 1)]
        tf = ctx["tsim"][final_match(ctx["tm"], 1)]
        if k == "champ":
            return fm["w"] == int(p[1])
        if k == "final":
            return (fm["a"] == int(p[1])) | (fm["b"] == int(p[1]))
        if k == "third":
            return ctx["psim"][final_match(ctx["pm"], 3)]["w"] == int(p[1])
        if k == "exact":
            x, y = (int(v) for v in p[1].split("-"))
            return pair(fm["a"], fm["b"], x, y)
        if k == "tloser":
            return tf["l"] == int(p[1])
        if k == "tfinal":
            return (tf["a"] == int(p[1])) | (tf["b"] == int(p[1]))
        if k == "texact":
            x, y = (int(v) for v in p[1].split("-"))
            return pair(tf["a"], tf["b"], x, y)
        if k == "sp":
            kind, yes = p[1], p[-1] == "y"
            if kind == "any_ge":
                hit = week(p[2])[0].max(axis=1) >= float(p[3])
            elif kind == "any_lt":
                hit = week(p[2])[0].min(axis=1) < float(p[3])
            elif kind == "toilet_gt_playoff":
                r = int(p[2]) - start + 1
                W = S[:, r - 1, :]
                pt = [col[int(ctx["psim"][g["m"]][s][0])] for g in ctx["pm"] if g["r"] == r for s in ("a", "b")]
                tt = [col[int(ctx["tsim"][g["m"]][s][0])] for g in ctx["tm"] if g["r"] == r for s in ("a", "b")]
                hit = W[:, tt].max(axis=1) > W[:, pt].max(axis=1)
            elif kind == "champ_seed12":
                hit = np.isin(fm["w"], [t for t in col if ctx["seeds"][t] <= 2])
            elif kind == "champ_r1":
                hit = np.isin(fm["w"], [t for g in ctx["pm"] if g["r"] == 1 for t in (g["t1"], g["t2"]) if t])
            elif kind == "final_margin_lt":
                hit = np.abs(fm["sa"] - fm["sb"]) < float(p[2])
            elif kind == "champ_final_ge":
                hit = np.maximum(fm["sa"], fm["sb"]) >= float(p[2])
            elif kind == "tloser_final_lt":
                hit = np.minimum(tf["sa"], tf["sb"]) < float(p[2])
            else:
                return None
            return hit if yes else ~hit
    except (KeyError, ValueError, IndexError):
        return None
    return None


def _f1(x):
    return f"{x:.1f}".replace(".", ",")


def leg_projection(sid, week, teams, week_scores, names):
    """Projeção (ou placar final) que interessa para a perna, em texto pronto para o site. None se não se aplica.

    teams: {rid: {'proj': projeção do Sleeper já com os pontos feitos, 'feito': pontos já feitos}} da semana atual.
    """
    p = sid.split(":")
    k = p[0]
    if k not in ("ml", "hc", "tot", "mg", "pts", "hi", "lo"):
        return None
    w = int(p[1])
    if w in week_scores:
        final, val, done = True, {t: float(v) for t, v in week_scores[w].items()}, {}
    elif w == week and teams:
        final, val = False, {t: float(v["proj"]) for t, v in teams.items()}
        done = {t: float(v.get("feito") or 0.0) for t, v in teams.items()}
    else:
        return None
    word = "Placar final" if final else "Projeção"

    def ja(*ts):
        d = sum(done.get(t, 0.0) for t in ts)
        return f" (já fez {_f1(d)})" if d > 0 else ""

    if k == "pts":
        t, line = int(p[2]), float(p[4])
        return {"txt": f"{word}: {_f1(val[t])}{ja(t)}", "need": f"precisa {'passar de' if p[3] == 'o' else 'ficar abaixo de'} {fmt(line)}",
                "ok": bool(val[t] > line if p[3] == "o" else val[t] < line), "final": final,
                "bar": {"val": round(val[t], 1), "line": line, "done": round(done.get(t, 0.0), 1)}}
    a, b = (int(p[2]), int(p[3])) if k not in ("hi", "lo") else (None, None)
    if k == "tot":
        tot, line = val[a] + val[b], float(p[5])
        return {"txt": f"{word} do jogo: {_f1(tot)}{ja(a, b)}", "need": f"precisa {'passar de' if p[4] == 'o' else 'ficar abaixo de'} {fmt(line)}",
                "ok": bool(tot > line if p[4] == "o" else tot < line), "final": final,
                "bar": {"val": round(tot, 1), "line": line, "done": round(done.get(a, 0.0) + done.get(b, 0.0), 1)}}
    if k in ("ml", "hc"):
        me = int(p[4])
        other = b if me == a else a
        m = val[me] - val[other]
        score = f"{word}: {names[me]} {_f1(val[me])} x {_f1(val[other])} {names[other]}"
        if k == "ml":
            return {"txt": score, "need": "precisa vencer", "ok": bool(m > 0), "final": final}
        line = float(p[5])
        need = f"precisa vencer por mais de {fmt(-line)}" if line < 0 else f"não pode perder por mais de {fmt(line)}"
        return {"txt": score, "need": need, "ok": bool(m + line > 0), "final": final}
    if k == "mg":
        lo, hi = p[4].split("-")
        m = abs(val[a] - val[b])
        need = f"precisa ser de {lo} ou mais" if not hi else f"precisa ficar abaixo de {hi}" if lo == "0" else f"precisa ficar entre {lo} e {hi}"
        return {"txt": f"{word}: diferença de {_f1(m)} pontos", "need": need,
                "ok": bool(m >= float(lo) and (not hi or m < float(hi))), "final": final}
    t = int(p[2])
    order = sorted(val, key=lambda x: -val[x] if k == "hi" else val[x])
    rank = order.index(t) + 1
    kind = "maior" if k == "hi" else "menor"
    return {"txt": f"{word}: {_f1(val[t])}{ja(t)}, hoje o {rank}º {kind} da rodada", "need": f"precisa ser o {kind}",
            "ok": rank == 1, "final": final}


def live_bets(ctx, bets, cfg, teams, week_scores):
    """Para cada aposta em aberto: chance, odd que ela teria hoje e quanto a casa pagaria para encerrar.

    odd de hoje = 1 / (chance x margem), na linha que a pessoa pegou (sem o ajuste de exposição).
    Encerrar = valor x odd travada / odd de hoje (a margem entra uma vez por perna ainda indefinida), limitado
    ao retorno possível. Aposta que não mexeu vale o que foi apostado. É só referência: não existe encerramento.
    """
    mg = cfg["margin"]["default"]
    lo_odd = cfg["odds"]["min"]

    def odd_now(p):
        return None if p <= 0 else min(999.0, max(lo_odd, floor(100.0 / (p * mg) + 1e-9) / 100))

    out = {}
    for b in bets:
        if b["status"] != "confirmada":
            continue
        masks = [sel_mask(ctx, leg["id"]) for leg in b["pernas"]]
        if any(m is None for m in masks):
            continue
        both = np.ones(ctx["S"].shape[0], dtype=bool)
        legs = []
        for leg, m in zip(b["pernas"], masks):
            both &= m
            p = float(m.mean())
            legs.append({"p": round(p, 4), "odd": odd_now(p),
                         "proj": leg_projection(leg["id"], ctx["week"], teams, week_scores, ctx["names"])})
        p = float(both.mean())
        odds = [leg["odd"] for leg in legs]
        total = None if any(o is None for o in odds) else min(9999.0, round(float(np.prod(odds)), 2))
        k = sum(1 for leg in legs if 0.0 < leg["p"] < 1.0)
        cash = min(b["valor"] * b["odd"], b["valor"] * b["odd"] * p * mg ** k)
        out[b["id"]] = {"p": round(p, 4), "odd": total, "cashout": round(cash, 2), "legs": legs}
    return out


# ---------------------------------------------------------------- limites e bilhete

def max_stake(odd, cfg):
    for tier in cfg["limits"]:
        if tier["max_odd"] is None or odd <= tier["max_odd"] + 1e-9:
            return tier["max_stake"]
    return cfg["limits"][-1]["max_stake"]


def multi_odd(odds):
    return round(prod(odds), 2)


def open_stake_by_side(bets, apelido):
    """Quanto a pessoa já tem em aberto em cada seleção (simples e pernas de múltipla), por side_key."""
    out = {}
    who = (apelido or "").strip().lower()
    for b in bets:
        if b["status"] != "confirmada" or b["apelido"].strip().lower() != who:
            continue
        for k in {side_key(leg["id"]) for leg in b["pernas"]}:
            out[k] = out.get(k, 0.0) + b["valor"]
    return out


def validate_ticket(tipo, legs, valor, cfg, prior=None):
    """legs: [{'id', 'odd'}]. prior: open_stake_by_side da pessoa. Retorna lista de erros (vazia = ok)."""
    errs = []
    if valor <= 0:
        errs.append("Valor deve ser maior que zero.")
    if not legs:
        errs.append("Bilhete vazio.")
    if tipo == "M":
        if len(legs) < 2:
            errs.append("Múltipla precisa de pelo menos 2 seleções.")
        mx = cfg.get("max_multi_legs")
        if mx and len(legs) > mx:
            errs.append(f"Múltipla aceita no máximo {mx} seleções; o bilhete tem {len(legs)}.")
        for i, a in enumerate(legs):
            for b in legs[i + 1:]:
                if conflict(a["id"], b["id"]):
                    errs.append(f"Seleções correlacionadas na mesma múltipla: {a['id']} e {b['id']}.")
        odd = multi_odd([l["odd"] for l in legs])
        lim = max_stake(odd, cfg)
        if valor > lim:
            errs.append(f"Limite de R$ {lim} para odd {odd:.2f}; aposta de R$ {valor:g}.")
    else:
        for l in legs:
            lim = max_stake(l["odd"], cfg)
            if valor > lim:
                errs.append(f"Limite de R$ {lim} para odd {l['odd']:.2f} ({l['id']}); aposta de R$ {valor:g}.")
    # limite acumulado: o que a pessoa já tem em aberto na mesma seleção conta junto
    if prior and not errs:
        for l in legs:
            had = prior.get(side_key(l["id"]), 0.0)
            lim = max_stake(l["odd"], cfg)
            if had and had + valor > lim + 1e-9:
                errs.append(f"Já há R$ {had:g} em aberto em {l['id']}; o limite nessa odd ({l['odd']:.2f}) é R$ {lim}, "
                            f"então cabem mais R$ {max(0.0, lim - had):g}.")
    return errs


def _checksum(data: bytes):
    return f"{sum((i + 1) * b for i, b in enumerate(data)) % 65536:04x}"


def encode_ticket(tipo, valor, apelido, legs):
    payload = "|".join(["1", tipo, f"{valor:g}", apelido.replace("|", " "), ";".join(f"{l['id']}@{l['odd']:.2f}" for l in legs)])
    raw = payload.encode("utf-8")
    return "FDH-" + base64.urlsafe_b64encode(raw).decode().rstrip("=") + "-" + _checksum(raw)


def decode_ticket(code):
    code = code.strip()
    if not code.startswith("FDH-") or code.count("-") < 2:
        raise ValueError("Código não começa com FDH- ou está incompleto.")
    body, chk = code[4:].rsplit("-", 1)
    raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
    if _checksum(raw) != chk.lower():
        raise ValueError("Código corrompido (checksum não confere).")
    ver, tipo, valor, apelido, legs = raw.decode("utf-8").split("|")
    if ver != "1" or tipo not in ("S", "M"):
        raise ValueError("Versão ou tipo de bilhete desconhecido.")
    out = []
    for part in legs.split(";"):
        sid, odd = part.rsplit("@", 1)
        out.append({"id": sid, "odd": float(odd)})
    return {"tipo": tipo, "valor": float(valor), "apelido": apelido, "legs": out}


# ---------------------------------------------------------------- fatos e liquidação

def build_facts(scores_by_week, pm, tm, start_week, partial=None):
    """scores_by_week {semana: {rid: pts}} só de semanas encerradas.

    partial (semana em andamento): {'week', 'final': {rid: pts de quem não tem mais ninguém para jogar},
    'now': {rid: pts até agora, os 10 times}, 'left': {rid: jogadores que faltam}}. Os jogos em que os dois
    times já fecharam entram na chave; o resto da semana é liquidado só no que já está matematicamente decidido.
    """
    by_round = {w - start_week + 1: sc for w, sc in scores_by_week.items()}
    if partial:
        by_round[partial["week"] - start_week + 1] = dict(partial["final"])
    pr, tr = resolve_bracket(pm, by_round), resolve_bracket(tm, by_round)
    fin, thr, tfin = pr[final_match(pm, 1)], pr[final_match(pm, 3)], tr[final_match(tm, 1)]

    def possible(matches, res, m):
        """Times que ainda podem jogar a partida m."""
        g = next(x for x in matches if x["m"] == m)
        out = set()
        for i in ("1", "2"):
            if g["f" + i]:
                kind, ref = g["f" + i]
                known = res[ref][kind]
                out |= {known} if known is not None else possible(matches, res, ref)
            elif g["t" + i]:
                out.add(g["t" + i])
        return out

    out_title = [g["l"] for g in pr.values() if g["l"] is not None and not (g["p"] == 3)]

    def pair(g):
        return [g["a"], g["b"]] if g["a"] is not None and g["b"] is not None else None

    rounds = {}
    for name, res in (("playoff", pr), ("toilet", tr)):
        for g in res.values():
            if g["a"] is not None and g["b"] is not None:
                rounds.setdefault(str(g["r"] + start_week - 1), {"playoff": [], "toilet": []})[name] += [g["a"], g["b"]]
    return {
        "scores": {str(w): {str(t): p for t, p in sc.items()} for w, sc in scores_by_week.items()},
        "final_week": max(g["r"] for g in pm) + start_week - 1,
        "playoff": {"champion": fin["w"], "finalists": pair(fin), "third": thr["w"], "out_of_title": out_title,
                    "can_final": sorted(possible(pm, pr, final_match(pm, 1))), "can_third": sorted(possible(pm, pr, final_match(pm, 3))),
                    "r1": [t for g in pm if g["r"] == 1 for t in (g["t1"], g["t2"]) if t]},
        "toilet": {"loser": tfin["l"], "finalists": pair(tfin), "can_final": sorted(possible(tm, tr, final_match(tm, 1)))},
        "round_teams": rounds,
        "partial": None if not partial else {
            "week": str(partial["week"]), "final": {str(t): p for t, p in partial["final"].items()},
            "now": {str(t): p for t, p in partial["now"].items()}, "left": {str(t): n for t, n in partial["left"].items()}},
    }


def _wl(cond):
    return "ganhou" if cond else "perdeu"


SAFE_DROP = 5.0     # quanto um time que ainda joga pode, no pior caso, perder de pontos (fumble, interceptação)
PLAYER_CAP = 60.0   # teto de pontos de um jogador numa partida


def _settle_partial(sel_id, facts):
    """Semana em andamento: só o que já está decidido, qualquer que seja o resultado dos jogos que faltam."""
    part = facts["partial"]
    p = sel_id.split(":")
    k = p[0]
    fin, now, left = part["final"], part["now"], part["left"]
    act = _active(facts, part["week"])
    if act is not None and k in ("hi", "lo", "sp"):
        now = {t: v for t, v in now.items() if t in act}
    lo = lambda t: fin[t] if t in fin else now[t] - SAFE_DROP                          # noqa: E731  mínimo garantido
    hi = lambda t: fin[t] if t in fin else now[t] + PLAYER_CAP * max(1, left.get(t, 1))  # noqa: E731  máximo possível
    if k in ("ml", "hc", "tot", "mg"):
        w, a, b = p[1], p[2], p[3]
        if a in fin and b in fin:
            return settle_selection(sel_id, {**facts, "partial": None, "scores": {**facts["scores"], w: {a: fin[a], b: fin[b]}}})
        if k == "tot":
            line, over = float(p[5]), p[4] == "o"
            if lo(a) + lo(b) > line:
                return _wl(over)
            if hi(a) + hi(b) < line:
                return _wl(not over)
        return None
    if k == "pts":
        t, line, over = p[2], float(p[4]), p[3] == "o"
        if lo(t) > line:
            return _wl(over)
        if hi(t) < line:
            return _wl(not over)
        return None
    if k in ("hi", "lo"):
        t = p[2]
        others = [u for u in now if u != t]
        if k == "hi":
            if any(lo(u) > hi(t) for u in others):
                return "perdeu"
            return "ganhou" if all(hi(u) < lo(t) for u in others) else None
        if any(hi(u) < lo(t) for u in others):
            return "perdeu"
        return "ganhou" if all(lo(u) > hi(t) for u in others) else None
    if k == "sp":
        kind, yes = p[1], p[-1] == "y"
        hit = None
        if kind == "any_ge":
            x = float(p[3])
            hit = True if any(lo(u) >= x for u in now) else False if all(hi(u) < x for u in now) else None
        elif kind == "any_lt":
            x = float(p[3])
            hit = True if any(hi(u) < x for u in now) else False if all(lo(u) >= x for u in now) else None
        elif kind == "toilet_gt_playoff":
            rt = facts["round_teams"].get(p[2])
            if rt and rt["toilet"] and rt["playoff"]:
                tt, pt = [str(t) for t in rt["toilet"]], [str(t) for t in rt["playoff"]]
                if max(lo(t) for t in tt) > max(hi(t) for t in pt):
                    hit = True
                elif max(hi(t) for t in tt) < max(lo(t) for t in pt):
                    hit = False
        return None if hit is None else _wl(hit == yes)
    return None


def _active(facts, week):
    """Times (str) que contam na semana para maior/menor placar e especiais; None = todos."""
    if int(week) < (facts.get("active_from") or 10 ** 9):
        return None
    rt = facts["round_teams"].get(str(week))
    return None if not rt else {str(t) for t in rt["playoff"] + rt["toilet"]}


def _week_vals(facts, week):
    act = _active(facts, week)
    return [v for t, v in facts["scores"][str(week)].items() if act is None or t in act]


def settle_selection(sel_id, facts, seeds=None):
    """'ganhou' | 'perdeu' | 'anulada' | None (ainda sem resultado)."""
    p = sel_id.split(":")
    k = p[0]
    sc_all = facts["scores"]
    po, to = facts["playoff"], facts["toilet"]
    part = facts.get("partial")
    if part:
        wk = p[1] if k in ("ml", "hc", "tot", "mg", "pts", "hi", "lo") else p[2] if k == "sp" and p[1] in ("any_ge", "any_lt", "toilet_gt_playoff") else None
        if wk == part["week"] and wk not in sc_all:
            return _settle_partial(sel_id, facts)

    def sc(week, rid):
        return sc_all[str(week)][str(rid)]

    if k in ("ml", "hc", "tot", "mg"):
        w, a, b = p[1], int(p[2]), int(p[3])
        if w not in sc_all:
            return None
        sa, sb = sc(w, a), sc(w, b)
        if k == "ml":
            if sa == sb:
                return "anulada"
            return _wl((sa > sb) == (int(p[4]) == a))
        if k == "hc":
            pick, line = int(p[4]), float(p[5])
            d = sa - sb if pick == a else sb - sa
            return _wl(d + line > 0)
        if k == "tot":
            return _wl((sa + sb > float(p[5])) == (p[4] == "o"))
        lo, hi = p[4].split("-")
        m = abs(sa - sb)
        return _wl(m >= float(lo) and (hi == "" or m < float(hi)))
    if k == "pts":
        if p[1] not in sc_all:
            return None
        return _wl((sc(p[1], p[2]) > float(p[4])) == (p[3] == "o"))
    if k in ("hi", "lo"):
        if p[1] not in sc_all:
            return None
        vals = _week_vals(facts, p[1])
        target = max(vals) if k == "hi" else min(vals)
        return _wl(sc(p[1], p[2]) == target)
    if k == "champ":
        t = int(p[1])
        if po["champion"] is not None:
            return _wl(po["champion"] == t)
        return "perdeu" if t in po["out_of_title"] or t not in po.get("can_final", [t]) else None
    if k == "final":
        t = int(p[1])
        if po["finalists"]:
            return _wl(t in po["finalists"])
        return "perdeu" if t in po["out_of_title"] or t not in po.get("can_final", [t]) else None
    # Quem não pode mais chegar à partida decisiva já perdeu, mesmo antes de ela ser definida.
    if k == "third":
        if po["third"] is not None:
            return _wl(po["third"] == int(p[1]))
        return "perdeu" if int(p[1]) not in po.get("can_third", [int(p[1])]) else None
    if k == "exact":
        ts = [int(x) for x in p[1].split("-")]
        if po["finalists"]:
            return _wl(sorted(po["finalists"]) == sorted(ts))
        return "perdeu" if any(t not in po.get("can_final", ts) for t in ts) else None
    if k == "tloser":
        if to["loser"] is not None:
            return _wl(to["loser"] == int(p[1]))
        return "perdeu" if int(p[1]) not in to.get("can_final", [int(p[1])]) else None
    if k == "texact":
        ts = [int(x) for x in p[1].split("-")]
        if to["finalists"]:
            return _wl(sorted(to["finalists"]) == sorted(ts))
        return "perdeu" if any(t not in to.get("can_final", ts) for t in ts) else None
    if k == "tfinal":
        if to["finalists"]:
            return _wl(int(p[1]) in to["finalists"])
        return "perdeu" if int(p[1]) not in to.get("can_final", [int(p[1])]) else None
    if k == "sp":
        kind, yes = p[1], p[-1] == "y"
        fw = str(facts["final_week"])
        if kind in ("any_ge", "any_lt"):
            if p[2] not in sc_all:
                return None
            vals = _week_vals(facts, p[2])
            hit = max(vals) >= float(p[3]) if kind == "any_ge" else min(vals) < float(p[3])
            return _wl(hit == yes)
        if kind == "toilet_gt_playoff":
            if p[2] not in sc_all:
                return None
            rt = facts["round_teams"][p[2]]
            hit = max(sc(p[2], t) for t in rt["toilet"]) > max(sc(p[2], t) for t in rt["playoff"])
            return _wl(hit == yes)
        if kind in ("champ_seed12", "champ_r1"):
            ok = (lambda t: seeds[str(t)] <= 2) if kind == "champ_seed12" else (lambda t: t in po["r1"])
            if po["champion"] is not None:
                return _wl(ok(po["champion"]) == yes)
            # já decidido se todos (ou nenhum) dos que ainda podem ser campeões se encaixam
            alive = [ok(t) for t in po.get("can_final", [])]
            return None if not alive or len(set(alive)) > 1 else _wl(alive[0] == yes)
        if kind == "final_margin_lt":
            if po["champion"] is None:
                return None
            a, b = po["finalists"]
            return _wl((abs(sc(fw, a) - sc(fw, b)) < float(p[2])) == yes)
        if kind == "champ_final_ge":
            return None if po["champion"] is None else _wl((sc(fw, po["champion"]) >= float(p[2])) == yes)
        if kind == "tloser_final_lt":
            return None if to["loser"] is None else _wl((sc(fw, to["loser"]) < float(p[2])) == yes)
    raise ValueError(f"Seleção desconhecida: {sel_id}")


def settle_bet(bet, facts, seeds):
    """Atualiza status das pernas e da aposta. Retorna True se a aposta foi liquidada agora."""
    if bet["status"] != "confirmada":
        return False
    for leg in bet["pernas"]:
        if leg.get("status", "aberta") == "aberta":
            r = settle_selection(leg["id"], facts, seeds)
            if r:
                leg["status"] = r
    sts = [leg["status"] for leg in bet["pernas"]]
    if "perdeu" in sts:
        bet["status"], bet["retorno"] = "perdeu", 0.0
    elif "aberta" in sts:
        return False
    elif all(s == "anulada" for s in sts):
        bet["status"], bet["retorno"] = "anulada", round(bet["valor"], 2)
    else:
        odd = multi_odd([leg["odd"] for leg in bet["pernas"] if leg["status"] == "ganhou"])
        bet["status"], bet["retorno"] = "ganhou", round(bet["valor"] * odd, 2)
    return True
