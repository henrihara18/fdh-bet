"""FDH Bet: busca dados no Sleeper, simula as chaves e regrava data/odds.json.

Uso: python -m fdh.price [--print]
"""
from __future__ import annotations

import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import model

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.sleeper.app/v1"
API2 = "https://api.sleeper.com"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
POS = "season_type=regular&position[]=QB&position[]=RB&position[]=WR&position[]=TE"
ESPN_ABBR = {"WSH": "WAS"}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "fdh-bet"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode("utf-8"))


def load_json(path, default):
    p = ROOT / path
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def kickoffs(season, week, sched_week, warnings, now):
    """{time NFL: (iso do kickoff, 'pre' | 'in' | 'post')} para a semana.

    'post' só quando a ESPN e o Sleeper concordam que o jogo acabou; 'pre' só quando os dois dizem que não
    começou e o horário ainda não chegou. Na dúvida é 'in' (apostas fechadas).
    """
    espn = {}
    try:
        data = get(f"{ESPN}?seasontype=2&week={week}&dates={season}")
        for ev in data["events"]:
            when = iso(datetime.fromisoformat(ev["date"].replace("Z", "+00:00")))
            for c in ev["competitions"][0]["competitors"]:
                ab = c["team"]["abbreviation"]
                espn[ESPN_ABBR.get(ab, ab)] = (when, ev["status"]["type"]["state"])
    except Exception as e:  # noqa: BLE001
        warnings.append(f"Horários da ESPN indisponíveis ({e}); usando a data do Sleeper às 14h UTC.")
    out = {}
    for g in sched_week:
        sl = {"pre_game": "pre", "complete": "post"}.get(g["status"], "in")
        for t in (g["home"], g["away"]):
            when, es = espn.get(t, (g["date"] + "T14:00:00Z", sl))
            if es == "post" and sl == "post":
                state = "post"
            elif es == "pre" and sl == "pre" and iso(now) < when:
                state = "pre"
            else:
                state = "in"
            out[t] = (when, state)
    return out


def fallback_projections(season, week, n, scoring):
    """Média do jogador nos últimos n jogos (pontos com o scoring da liga)."""
    acc = {}
    for w in range(week - 1, max(0, week - 1 - n), -1):
        for row in get(f"{API2}/stats/nfl/{season}/{w}?{POS}"):
            if row["stats"].get("gp"):
                acc.setdefault(row["player_id"], {"pts": [], "player": row["player"], "team": row["team"]})
                acc[row["player_id"]]["pts"].append(model.score_stats(row["stats"], scoring))
    return {pid: {"pts": sum(v["pts"]) / len(v["pts"]), "player": v["player"], "team": v["team"]} for pid, v in acc.items()}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    cfg = load_json("config.json", None)
    lid, season, start = cfg["league_id"], cfg["season"], cfg["playoff_week_start"]
    now = datetime.now(timezone.utc)
    warnings = []

    # Trava: com "freeze": true no config, as odds e linhas publicadas não mudam (nem por projeção nem
    # por exposição). Só o aberto/fechado de cada mercado continua acompanhando o kickoff.
    if cfg.get("freeze") and (ROOT / "data/odds.json").exists():
        out = load_json("data/odds.json", {})
        for mk in out.get("markets", []):
            mk["open"] = not out.get("live") and iso(now) < mk["closes_at"]
        out["frozen"] = True
        out["suspended"] = bool(cfg.get("suspended"))
        out["api_url"] = cfg.get("api_url", "")
        out["max_multi_legs"] = cfg.get("max_multi_legs")
        (ROOT / "data/odds.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print("Odds travadas (freeze): nada foi reprecificado.", file=sys.stderr)
        if "--print" in argv:
            print_odds(out)
        return out

    league = get(f"{API}/league/{lid}")
    scoring = league["scoring_settings"]
    users = {u["user_id"]: u["display_name"] for u in get(f"{API}/league/{lid}/users")}
    rosters = get(f"{API}/league/{lid}/rosters")
    names = {r["roster_id"]: users.get(r["owner_id"], f"time {r['roster_id']}") for r in rosters}
    rids = sorted(names)
    n_playoff = league["settings"]["playoff_teams"]
    pm = model.normalize_bracket(get(f"{API}/league/{lid}/winners_bracket"))
    last_week = start + max(g["r"] for g in pm) - 1

    sched = get(f"{API2}/schedule/nfl/regular/{season}")
    by_week = {}
    for g in sched:
        by_week.setdefault(g["week"], []).append(g)
    done = lambda w: bool(by_week.get(w)) and all(g["status"] == "complete" for g in by_week[w])  # noqa: E731
    cw = next((w for w in range(start, last_week + 1) if not done(w)), None)

    # pontos de todas as semanas encerradas e classificação da temporada regular
    matchups = {w: get(f"{API}/league/{lid}/matchups/{w}") for w in range(1, (cw or last_week) + 1)}
    points = {t: [] for t in rids}
    wins = {t: 0 for t in rids}
    reg_pts = {t: 0.0 for t in rids}
    week_scores = {}
    for w, ms in matchups.items():
        if not done(w):
            continue
        # custom_points = placar corrigido à mão pelo comissário; vale no lugar do calculado
        sc = {m["roster_id"]: float(m["custom_points"] if m.get("custom_points") is not None else m["points"] or 0.0) for m in ms}
        for t in rids:
            points[t].append(sc[t])
        if w < start:
            pairs = {}
            for m in ms:
                pairs.setdefault(m["matchup_id"], []).append(m["roster_id"])
            for pr in pairs.values():
                if len(pr) == 2 and sc[pr[0]] != sc[pr[1]]:
                    wins[max(pr, key=lambda t: sc[t])] += 1
            for t in rids:
                reg_pts[t] += sc[t]
        else:
            week_scores[w] = sc
    # Seeds: classificação oficial do Sleeper (vitórias, depois pontos). Os placares de /matchups nem sempre
    # batem com ela (correções de estatística), então a classificação do Sleeper manda.
    # Depois que os playoffs começam, os seeds ficam congelados no que já estava em odds.json.
    prev = load_json("data/odds.json", {})
    if week_scores and prev.get("seeds"):
        seeds = {int(t): s for t, s in prev["seeds"].items()}
    else:
        sl = sorted(rosters, key=lambda r: (-r["settings"]["wins"], -(r["settings"]["fpts"] + r["settings"].get("fpts_decimal", 0) / 100)))
        seeds = {r["roster_id"]: i + 1 for i, r in enumerate(sl)}
        calc = sorted(rids, key=lambda t: (-wins[t], -reg_pts[t]))
        if calc != [r["roster_id"] for r in sl]:
            print("nota: classificação recalculada pelos placares de /matchups difere da oficial do Sleeper; usando a oficial.", file=sys.stderr)
    tm = model.toilet_bracket({s: t for t, s in seeds.items()})
    facts = model.build_facts(week_scores, pm, tm, start)
    facts["active_from"] = cfg.get("active_only_from_week")
    season_mean = model.shrunk_means(points, cfg["model"]["shrink_weeks"])

    bets = load_json("data/bets.json", {"bets": []})["bets"]
    prev_odds = {s["id"]: s["odd"] for m in prev.get("markets", []) for s in m["sels"]}
    prev_arrows = {s["id"]: s.get("prev") for m in prev.get("markets", []) for s in m["sels"]}

    out = {
        "updated_at": iso(now), "season": season, "week": cw, "league": league["name"],
        "teams": {}, "markets": [], "warnings": warnings, "facts": facts,
        "seeds": {str(t): s for t, s in seeds.items()}, "names": {str(t): n for t, n in names.items()},
        "limits": cfg["limits"], "whatsapp": cfg["whatsapp"], "projection_source": None, "frozen": False,
        # suspended: o site não deixa montar bilhete (as odds continuam sendo recalculadas)
        "suspended": bool(cfg.get("suspended")),
        # api_url: endpoint da Vercel que recebe a aposta direto do site; vazio = bilhete pelo WhatsApp
        "api_url": cfg.get("api_url", ""),
        "max_multi_legs": cfg.get("max_multi_legs"),
    }

    if cw is not None:
        # ---- projeção dos titulares da semana atual
        try:
            raw = get(f"{API2}/projections/nfl/{season}/{cw}?{POS}")
            proj = {p["player_id"]: {"pts": model.score_stats(p["stats"], scoring), "player": p["player"], "team": p["team"]} for p in raw}
            if len(proj) < 100:
                raise RuntimeError(f"só {len(proj)} jogadores")
            out["projection_source"] = "projeções do Sleeper"
        except Exception as e:  # noqa: BLE001
            n = cfg["model"]["fallback_last_games"]
            warnings.append(f"Projeções do Sleeper falharam ({e}); usando a média dos últimos {n} jogos de cada jogador.")
            proj = fallback_projections(season, cw, n, scoring)
            out["projection_source"] = f"média dos últimos {n} jogos"
        kick = kickoffs(season, cw, by_week.get(cw, []), warnings, now)
        # Jogo em andamento: tudo fechado. Entre um jogo e outro: tudo reabre, já com os pontos reais de quem
        # jogou, e fecha de novo no próximo kickoff da rodada.
        live = any(st == "in" for _, st in kick.values())
        week_close = min((k for k, st in kick.values() if st == "pre"), default=iso(now))
        out["live"] = live
        # ---- pontos esperados: melhor escalação possível do elenco (não a escalação do momento)
        players_db = None
        manual = cfg["model"].get("projection_overrides", {})
        slots = [x for x in league["roster_positions"] if x != "BN"]
        exp, team_close, done_pts, share = {}, {}, {}, {}

        def player_row(pid):
            nonlocal players_db
            info = proj.get(pid)
            if info is None:
                if players_db is None:
                    players_db = get(f"{API}/players/nfl")
                pl = players_db.get(pid, {})
                info = {"pts": 0.0, "player": pl, "team": pl.get("team")}
            pl, team = info["player"], info["team"]
            status, flag, pts = pl.get("injury_status"), None, info["pts"]
            if pid in manual:
                pts = float(manual[pid]["pts"])
            elif status in cfg["model"]["zero_status"]:
                flag, pts = status, 0.0
            elif team not in kick:
                flag, pts = "bye", 0.0
            return {"id": pid, "name": f"{pl.get('first_name', '')} {pl.get('last_name', '')}".strip() or pid,
                    "pos": pl.get("position", ""), "team": team or "", "proj": round(pts, 1), "flag": flag,
                    "status": status, "manual": pid in manual}

        for m in matchups[cw]:
            t = m["roster_id"]
            pool = {pid: player_row(pid) for pid in (m.get("players") or []) if pid not in ("0", 0, None)}
            current = [pid for pid in (m.get("starters") or []) if pid in pool]
            real = m.get("players_points") or {}
            for pid, r in pool.items():
                r["played"] = kick.get(r["team"], (None, "pre"))[1] != "pre"
                r["real"] = round(float(real.get(pid) or 0.0), 2) if r["played"] else None
            wo = model.week_outlook(pool, m.get("starters") or [], slots)
            best = wo["locked"] + wo["rest"]
            rows = [pool[pid] for pid in best]
            total = wo["rest_proj"]
            exp[t], done_pts[t], share[t] = total, wo["done"], wo["share"]
            team_close[t] = week_close
            out["teams"][str(t)] = {
                "name": names[t], "seed": seeds[t], "exp": round(total, 1),
                "feito": round(wo["done"], 2), "jogaram": len(wo["locked"]), "faltam": len(wo["rest"]),
                "exp_escalado": round(sum(pool[pid]["real"] if pool[pid]["played"] else pool[pid]["proj"] for pid in current), 1),
                "starters": rows,
                "flags": [f"{pool[pid]['name']} ({pool[pid]['flag']})" for pid in current if pool[pid]["flag"]],
                "entram": [pool[pid]["name"] for pid in best if pid not in current],
                "saem": [pool[pid]["name"] for pid in current if pid not in best],
                "manuais": [f"{r['name']} {r['proj']:.1f}".replace(".", ",") for r in pool.values() if r["manual"]]}

        # ---- semana atual: mistura da projeção da melhor escalação com a média da temporada
        pw = cfg["model"].get("projection_weight", 1.0)
        # Com a rodada em andamento: pontos já feitos + a parte do time que ainda falta jogar.
        for t in rids:
            out["teams"][str(t)]["proj"] = round(done_pts[t] + exp[t], 1)
            exp[t] = done_pts[t] + pw * exp[t] + (1 - pw) * season_mean[t] * share[t]
            out["teams"][str(t)]["exp"] = round(exp[t], 1)
        out["projection_weight"] = pw
        # Liquidação antecipada: sem jogo em andamento, quem não tem mais ninguém para jogar já tem placar final.
        if not live and any(done_pts.values()):
            fim = {t: round(done_pts[t], 2) for t in rids if share[t] == 0.0}
            facts = model.build_facts(week_scores, pm, tm, start, {
                "week": cw, "final": fim, "now": {t: round(done_pts[t], 2) for t in rids},
                "left": {t: out["teams"][str(t)]["faltam"] for t in rids}})
            facts["active_from"] = cfg.get("active_only_from_week")
            out["facts"] = facts

        # ---- simulação
        mc = cfg["model"]
        col = {t: i for i, t in enumerate(rids)}
        rng = np.random.default_rng(mc["seed"])
        n_rounds = last_week - start + 1
        S = np.empty((mc["sims"], n_rounds, len(rids)))
        for r in range(n_rounds):
            w = start + r
            for t in rids:
                if w in week_scores:
                    S[:, r, col[t]] = week_scores[w][t]
                else:
                    mu = exp[t] if w == cw else season_mean[t]
                    sd = mc["sd"] * (share[t] ** 0.5 if w == cw else 1.0)   # só o que falta jogar varia
                    S[:, r, col[t]] = rng.normal(mu, sd, mc["sims"])
        ctx = {"week": cw, "start_week": start, "names": names, "seeds": seeds, "S": S, "col": col, "pm": pm, "tm": tm,
               "psim": model.simulate_bracket(pm, S, col), "tsim": model.simulate_bracket(tm, S, col),
               "n_playoff": n_playoff, "active_from": cfg.get("active_only_from_week"), "closes": {"week": week_close, "team": team_close}}
        exposures = model.exposure_by_side(bets)
        if cw == last_week:
            # Última semana: a exposição de campeão / 3º lugar / prenda passa para o "Vencedor" do jogo equivalente.
            def alias(sim, m, kind, invert=False):
                a, b = int(sim[m]["a"][0]), int(sim[m]["b"][0])
                for t, other in ((a, b), (b, a)):
                    x = exposures.get(f"{kind}:{t}", 0.0)
                    if x:
                        key = f"ml:{cw}:{a}:{b}:{other if invert else t}"
                        exposures[key] = exposures.get(key, 0.0) + x
            alias(ctx["psim"], model.final_match(pm, 1), "champ")
            alias(ctx["psim"], model.final_match(pm, 3), "third")
            alias(ctx["tsim"], model.final_match(tm, 1), "tloser", invert=True)   # prenda de T = vitória do outro
        for mk in model.build_markets(ctx, cfg):
            model.price_market(mk, exposures, cfg)
            mk["open"] = not live and iso(now) < mk["closes_at"]
            for s in mk["sels"]:
                s["p"] = round(s["p"], 4)
                old = prev_odds.get(s["id"])
                # a seta mostra a última mudança de odd; se nada mudou nesta rodada, mantém a anterior
                s["prev"] = old if old is not None and old != s["odd"] else prev_arrows.get(s["id"]) if old == s["odd"] else None
            out["markets"].append(mk)
        out["season_mean"] = {str(t): round(v, 1) for t, v in season_mean.items()}
        # como cada aposta em aberto está hoje (aba Apostas do site)
        act = model._active(facts, cw)
        for t, v in out["teams"].items():
            v["ativo"] = act is None or t in act      # eliminado: sem jogo na rodada, fora de todos os mercados
        out["bets_live"] = model.live_bets(ctx, bets, cfg, {int(t): v for t, v in out["teams"].items() if v["ativo"]}, week_scores)

    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data/odds.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    if not (ROOT / "data/bets.json").exists():
        (ROOT / "data/bets.json").write_text('{\n "bets": []\n}\n', encoding="utf-8")
    if "--print" in argv:
        print_odds(out)
    for wmsg in warnings:
        print("AVISO:", wmsg, file=sys.stderr)
    return out


def print_odds(out):
    print(f"FDH Bet | semana {out['week']} | {out['updated_at']} | fonte: {out['projection_source']}")
    print("\nPontos esperados (titulares):")
    for t in sorted(out["teams"].values(), key=lambda t: t["seed"]):
        extra = []
        if t["entram"]:
            extra.append(f"entra {', '.join(t['entram'])} / sai {', '.join(t['saem'])}")
        if t["manuais"]:
            extra.append(f"manual: {', '.join(t['manuais'])}")
        print(f"  {t['seed']:>2}. {t['name']:<20} {t['exp']:>6.1f}  (projeção {t['proj']:>5.1f}, escalado hoje {t['exp_escalado']:>5.1f})  {' | '.join(extra)}")
    sec = grp = None
    for m in out["markets"]:
        if m["section"] != sec:
            sec = m["section"]
            print(f"\n== {sec} ==")
        if m["group"] != grp and m["group"]:
            grp = m["group"]
            print(f"\n  {grp}  ({m['note']})")
        sels = "  |  ".join(f"{s['label']} {s['odd']:.2f}" for s in m["sels"])
        print(f"  {'' if m['open'] else '[FECHADO] '}{m['title']}: {sels}")


if __name__ == "__main__":
    main()
