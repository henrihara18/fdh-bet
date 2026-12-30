"""Testes: chave do toilet (avança quem perde), limites, múltiplas, código do bilhete e liquidação.

Rodar: python -m unittest discover -s tests -v
"""
import json
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fdh import model  # noqa: E402

CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
# seeds 6..10 -> rosters 6..10 (para facilitar a leitura)
SEEDS = {s: s for s in range(1, 11)}
COL = {t: t - 1 for t in range(1, 11)}


def scores(*rounds):
    """Cada rodada é um dict {rid: pts}; o resto fica em 100."""
    S = np.full((1, 3, 10), 100.0)
    for r, d in enumerate(rounds):
        for t, p in d.items():
            S[0, r, COL[t]] = p
    return S


class ToiletBracket(unittest.TestCase):
    def setUp(self):
        self.tm = model.toilet_bracket(SEEDS)

    def run_sim(self, *rounds):
        res = model.simulate_bracket(self.tm, scores(*rounds), COL)
        return {m: {k: int(v[0]) for k, v in g.items() if k in "abwl"} for m, g in res.items()}

    def test_structure(self):
        r1 = [g for g in self.tm if g["r"] == 1]
        self.assertEqual([(g["t1"], g["t2"]) for g in r1], [(6, 7)])
        semis = {g["m"]: g for g in self.tm if g["r"] == 2}
        self.assertEqual(semis[2]["t1"], 10)
        self.assertEqual(semis[2]["f2"], ("l", 1))  # 10º pega o PERDEDOR de 6º x 7º
        self.assertEqual((semis[3]["t1"], semis[3]["t2"]), (8, 9))
        final = next(g for g in self.tm if g["r"] == 3)
        self.assertEqual((final["f1"], final["f2"]), (("l", 2), ("l", 3)))

    def test_loser_advances_every_round(self):
        # semana 15: 6º faz 120, 7º faz 80 -> 7º perde e segue; 6º está livre
        # semana 16: 10º 90 x 7º 110 -> 10º perde e vai à final; 8º 70 x 9º 95 -> 8º perde e vai à final
        # semana 17: 10º 85 x 8º 60 -> 8º perde e paga a prenda
        r = self.run_sim({6: 120, 7: 80}, {10: 90, 7: 110, 8: 70, 9: 95}, {10: 85, 8: 60})
        self.assertEqual(r[1]["l"], 7)
        self.assertEqual((r[2]["a"], r[2]["b"]), (10, 7))
        self.assertEqual(r[2]["l"], 10)
        self.assertEqual(r[3]["l"], 8)
        self.assertEqual({r[4]["a"], r[4]["b"]}, {10, 8})
        self.assertEqual(r[4]["l"], 8)

    def test_winner_of_first_round_is_safe(self):
        rng = np.random.default_rng(1)
        S = rng.normal(100, 22, (5000, 3, 10))
        res = model.simulate_bracket(self.tm, S, COL)
        w1 = res[1]["w"]
        final = res[4]
        self.assertFalse(((final["a"] == w1) | (final["b"] == w1)).any())  # quem ganha na semana 15 nunca chega à final
        self.assertFalse((final["l"] == w1).any())
        # o perdedor do toilet perdeu todos os jogos que disputou
        loser = final["l"]
        for m in (2, 3):
            played = (res[m]["a"] == loser) | (res[m]["b"] == loser)
            self.assertTrue((res[m]["l"][played] == loser[played]).all())

    def test_probabilities_sum(self):
        rng = np.random.default_rng(2)
        S = rng.normal(100, 22, (20000, 3, 10))
        final = model.simulate_bracket(self.tm, S, COL)[4]
        p_loser = {t: float((final["l"] == t).mean()) for t in range(6, 11)}
        self.assertAlmostEqual(sum(p_loser.values()), 1.0)
        p_final = {t: float(((final["a"] == t) | (final["b"] == t)).mean()) for t in range(6, 11)}
        self.assertAlmostEqual(sum(p_final.values()), 2.0)
        # times iguais: 8º, 9º e 10º (que entram direto na semi) têm 1/4 de chance de pagar; 6º e 7º, 1/8
        self.assertAlmostEqual(p_loser[10], 0.25, delta=0.015)
        self.assertAlmostEqual(p_loser[8], 0.25, delta=0.015)
        self.assertAlmostEqual(p_loser[6], 0.125, delta=0.015)

    def test_resolve_matches_simulation(self):
        rounds = ({6: 120, 7: 80}, {10: 90, 7: 110, 8: 70, 9: 95}, {10: 85, 8: 60})
        by_round = {i + 1: {t: float(scores(*rounds)[0, i, COL[t]]) for t in COL} for i in range(3)}
        det = model.resolve_bracket(self.tm, by_round)
        sim = self.run_sim(*rounds)
        for m in sim:
            self.assertEqual(det[m]["l"], sim[m]["l"])
        # com só a semana 15 encerrada, a final ainda não tem times
        partial = model.resolve_bracket(self.tm, {1: by_round[1]})
        self.assertEqual(partial[2]["b"], 7)
        self.assertIsNone(partial[4]["a"])


class WinnersBracket(unittest.TestCase):
    RAW = [{"m": 1, "r": 1, "l": None, "w": None, "t1": 5, "t2": 6}, {"m": 2, "r": 2, "l": None, "w": None, "t1": 7, "t2": None},
           {"m": 3, "r": 2, "l": None, "w": None, "t1": 2, "t2": 8},
           {"p": 1, "m": 4, "r": 3, "l": None, "w": None, "t1": None, "t2": None, "t2_from": {"w": 3}, "t1_from": {"w": 2}},
           {"p": 3, "m": 5, "r": 3, "l": None, "w": None, "t1": None, "t2": None, "t2_from": {"l": 3}, "t1_from": {"l": 2}}]

    def test_bye_slot_is_inferred(self):
        pm = model.normalize_bracket(self.RAW)
        m2 = next(g for g in pm if g["m"] == 2)
        self.assertEqual(m2["f2"], ("w", 1))  # o seed 1 espera o VENCEDOR da 1ª rodada
        self.assertEqual(model.final_match(pm, 1), 4)
        self.assertEqual(model.final_match(pm, 3), 5)

    def test_winner_advances(self):
        pm = model.normalize_bracket(self.RAW)
        S = scores({5: 120, 6: 80}, {7: 90, 5: 110, 2: 130, 8: 70}, {5: 100, 2: 101, 7: 99, 8: 98})
        res = model.simulate_bracket(pm, S, COL)
        self.assertEqual(int(res[4]["w"][0]), 2)
        self.assertEqual({int(res[4]["a"][0]), int(res[4]["b"][0])}, {5, 2})
        self.assertEqual(int(res[5]["w"][0]), 7)


class BestLineup(unittest.TestCase):
    SLOTS = ["QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "FLEX"]

    def test_picks_best_and_fills_flex(self):
        pl = [("q1", "QB", 20), ("q2", "QB", 25), ("r1", "RB", 15), ("r2", "RB", 12), ("r3", "RB", 11), ("r4", "RB", 0),
              ("w1", "WR", 14), ("w2", "WR", 9), ("w3", "WR", 8), ("t1", "TE", 7), ("t2", "TE", 10)]
        best = model.best_lineup(pl, self.SLOTS)
        self.assertEqual(set(best), {"q2", "r1", "r2", "w1", "w2", "t2", "r3", "w3"})  # 2º QB não entra no flex
        self.assertEqual(len(best), 8)

    def test_short_roster(self):
        self.assertEqual(model.best_lineup([("q", "QB", 10), ("w", "WR", 5)], self.SLOTS), ["q", "w"])


class Limits(unittest.TestCase):
    def test_tiers(self):
        self.assertEqual(model.max_stake(1.50, CFG), 100)
        self.assertEqual(model.max_stake(5.00, CFG), 100)
        self.assertEqual(model.max_stake(5.01, CFG), 50)
        self.assertEqual(model.max_stake(10.00, CFG), 50)
        self.assertEqual(model.max_stake(10.01, CFG), 20)
        self.assertEqual(model.max_stake(50.0, CFG), 20)

    def test_single_validation(self):
        leg = [{"id": "champ:7", "odd": 2.63}]
        self.assertEqual(model.validate_ticket("S", leg, 100, CFG), [])
        self.assertTrue(model.validate_ticket("S", leg, 100.01, CFG))
        self.assertTrue(model.validate_ticket("S", [{"id": "champ:6", "odd": 37.78}], 21, CFG))
        self.assertEqual(model.validate_ticket("S", [{"id": "champ:6", "odd": 37.78}], 20, CFG), [])
        self.assertTrue(model.validate_ticket("S", leg, 0, CFG))

    def test_week_outlook_partial_round(self):
        slots = ["QB", "RB", "WR", "FLEX"]
        P = lambda pos, proj, played=False, real=None: {"pos": pos, "proj": proj, "played": played, "real": real}  # noqa: E731
        pool = {"q": P("QB", 20), "r": P("RB", 15), "w": P("WR", 12), "f": P("WR", 10), "b": P("RB", 14)}
        pre = model.week_outlook(pool, ["q", "r", "w", "f"], slots)
        self.assertEqual((pre["locked"], pre["done"], pre["share"]), ([], 0, 1.0))
        self.assertEqual(sorted(pre["rest"]), ["b", "q", "r", "w"])       # melhor escalação: o reserva b entra no flex
        # depois do jogo de quinta: o titular r fez 30, o reserva b jogou no banco e não pode mais entrar
        pool["r"] = P("RB", 15, True, 30.0); pool["b"] = P("RB", 14, True, 25.0)
        mid = model.week_outlook(pool, ["q", "r", "w", "f"], slots)
        self.assertEqual(mid["locked"], ["r"])
        self.assertEqual(mid["done"], 30.0)
        self.assertEqual(sorted(mid["rest"]), ["f", "q", "w"])
        self.assertEqual(mid["rest_proj"], 42)
        self.assertAlmostEqual(mid["share"], 42 / 57)
        # todos os titulares já jogaram: nada mais varia
        for k in "qwf":
            pool[k] = dict(pool[k], played=True, real=10.0)
        end = model.week_outlook(pool, ["q", "r", "w", "f"], slots)
        self.assertEqual((end["rest"], end["done"], end["share"]), ([], 60.0, 0.0))

    def test_leg_projection_texts(self):
        names = {1: "A", 2: "B", 3: "C"}
        teams = {1: {"proj": 110.0, "feito": 30.0}, 2: {"proj": 95.0, "feito": 0.0}, 3: {"proj": 120.0, "feito": 0.0}}
        lp = lambda sid, ws=None: model.leg_projection(sid, 15, teams, ws or {}, names)  # noqa: E731
        r = lp("pts:15:1:o:107.5")
        self.assertEqual((r["ok"], r["final"], r["bar"]), (True, False, {"val": 110.0, "line": 107.5, "done": 30.0}))
        self.assertIn("já fez 30,0", r["txt"])
        self.assertFalse(lp("pts:15:1:u:107.5")["ok"])
        self.assertTrue(lp("tot:15:1:2:u:206.5")["ok"])               # 205 projetado
        self.assertTrue(lp("ml:15:1:2:1")["ok"]); self.assertFalse(lp("ml:15:1:2:2")["ok"])
        self.assertFalse(lp("hc:15:1:2:1:-15.5")["ok"])               # vence por 15, precisava de mais de 15,5
        self.assertTrue(lp("hc:15:1:2:2:+15.5")["ok"])
        self.assertTrue(lp("mg:15:1:2:10-25")["ok"]); self.assertFalse(lp("mg:15:1:2:25-")["ok"])
        self.assertTrue(lp("hi:15:3")["ok"]); self.assertTrue(lp("lo:15:2")["ok"]); self.assertFalse(lp("lo:15:1")["ok"])
        self.assertIsNone(lp("champ:1")); self.assertIsNone(lp("pts:16:1:o:100.5"))   # longo prazo e semana futura
        fim = lp("pts:15:1:o:107.5", {15: {1: 99.0, 2: 80.0, 3: 100.0}})
        self.assertEqual((fim["ok"], fim["final"]), (False, True))

    def test_early_settlement_partial_week(self):
        # semana 15 em andamento: 1, 2, 3 e 4 já fecharam; 5 e 6 ainda têm um jogador cada
        facts = {"scores": {}, "final_week": 17, "playoff": {"champion": None, "finalists": None, "third": None, "out_of_title": [2], "r1": [1, 2]},
                 "toilet": {"loser": None, "finalists": None}, "round_teams": {"15": {"playoff": [1, 2], "toilet": [3, 4]}},
                 "partial": {"week": "15", "final": {"1": 120.0, "2": 66.9, "3": 122.0, "4": 106.0}, "now": {"1": 120.0, "2": 66.9, "3": 122.0, "4": 106.0, "5": 138.0, "6": 73.7},
                             "left": {"1": 0, "2": 0, "3": 0, "4": 0, "5": 1, "6": 1}}}
        s = lambda i: model.settle_selection(i, facts, {})  # noqa: E731
        self.assertEqual(s("ml:15:1:2:1"), "ganhou"); self.assertEqual(s("hc:15:1:2:2:+40.5"), "perdeu")
        self.assertEqual(s("tot:15:1:2:u:198.5"), "ganhou"); self.assertEqual(s("mg:15:1:2:40-"), "ganhou")
        self.assertEqual(s("pts:15:1:o:110.5"), "ganhou"); self.assertEqual(s("pts:15:2:o:93.5"), "perdeu")
        self.assertEqual(s("pts:15:5:o:117.5"), "ganhou")     # ainda joga, mas já passou da linha com folga
        self.assertIsNone(s("pts:15:5:o:136.5"))              # passou por pouco: espera fechar
        self.assertIsNone(s("pts:15:6:u:95.5")); self.assertEqual(s("pts:15:6:u:140.5"), "ganhou")
        self.assertEqual(s("lo:15:2"), "ganhou"); self.assertEqual(s("lo:15:6"), "perdeu"); self.assertEqual(s("lo:15:1"), "perdeu")
        self.assertEqual(s("hi:15:1"), "perdeu")              # o 5 já está na frente com folga
        self.assertIsNone(s("hi:15:5")); self.assertIsNone(s("hi:15:6"))   # o 6 ainda alcança com um jogo histórico
        self.assertEqual(s("hi:15:2"), "perdeu")
        self.assertEqual(s("sp:any_lt:15:70:y"), "ganhou"); self.assertEqual(s("sp:any_lt:15:70:n"), "perdeu")
        self.assertEqual(s("sp:any_ge:15:130:y"), "ganhou"); self.assertIsNone(s("sp:any_ge:15:150:y"))
        self.assertEqual(s("sp:toilet_gt_playoff:15:y"), "ganhou")
        self.assertEqual(s("champ:2"), "perdeu"); self.assertIsNone(s("champ:1")); self.assertIsNone(s("tloser:4"))
        self.assertIsNone(s("pts:16:1:o:100.5"))             # semana seguinte não entra

    def test_eliminated_teams_and_active_only(self):
        # semana 16 só com os times 1, 2, 4 e 5 em disputa; o 3 (livre do toilet) e o 6 (eliminado) fizeram os extremos
        facts = {"scores": {"16": {"1": 100.0, "2": 90.0, "3": 160.0, "4": 95.0, "5": 80.0, "6": 40.0}}, "final_week": 17, "active_from": 16,
                 "playoff": {"champion": None, "finalists": None, "third": None, "out_of_title": [6], "r1": [5, 6], "can_final": [1, 2, 5], "can_third": [1, 2, 5]},
                 "toilet": {"loser": None, "finalists": None, "can_final": [4, 9]}, "round_teams": {"16": {"playoff": [1, 5], "toilet": [2, 4]}}}
        s = lambda i: model.settle_selection(i, facts, {})  # noqa: E731
        self.assertEqual(s("hi:16:1"), "ganhou"); self.assertEqual(s("lo:16:5"), "ganhou")     # 3 e 6 não contam
        self.assertEqual(s("sp:any_ge:16:150:n"), "ganhou"); self.assertEqual(s("sp:any_lt:16:60:n"), "ganhou")
        facts["active_from"] = None
        self.assertEqual(s("hi:16:1"), "perdeu"); self.assertEqual(s("sp:any_lt:16:60:y"), "ganhou")   # regra antiga: os 10
        # quem não pode mais chegar à decisão perde na hora
        self.assertEqual(s("third:6"), "perdeu"); self.assertIsNone(s("third:5"))
        self.assertEqual(s("exact:2-6"), "perdeu"); self.assertIsNone(s("exact:1-2"))
        self.assertEqual(s("tloser:3"), "perdeu"); self.assertEqual(s("tfinal:3"), "perdeu"); self.assertIsNone(s("tloser:4"))
        self.assertEqual(s("texact:3-4"), "perdeu"); self.assertIsNone(s("texact:4-9"))
        # campeão sai da 1ª rodada: decidido quando ninguém (ou todo mundo) da 1ª rodada ainda pode ser campeão
        self.assertIsNone(s("sp:champ_r1:y"))                       # o 5 ainda pode
        facts["playoff"]["can_final"] = [1, 2]
        self.assertEqual(s("sp:champ_r1:y"), "perdeu"); self.assertEqual(s("sp:champ_r1:n"), "ganhou")

    def test_cumulative_limit_per_person(self):
        bets = [
            {"status": "confirmada", "apelido": "Beto ", "valor": 60, "pernas": [{"id": "champ:7", "odd": 2.6}]},
            {"status": "confirmada", "apelido": "beto", "valor": 15, "pernas": [{"id": "hc:15:5:6:5:-14.5", "odd": 1.8}, {"id": "tloser:9", "odd": 2.5}]},
            {"status": "perdeu", "apelido": "beto", "valor": 100, "pernas": [{"id": "final:7", "odd": 1.5}]},
            {"status": "confirmada", "apelido": "uri", "valor": 100, "pernas": [{"id": "final:2", "odd": 1.5}]},
        ]
        prior = model.open_stake_by_side(bets, "beto")
        self.assertEqual(prior, {"champ:7": 60.0, "hc:15:5:6:5": 15.0, "tloser:9": 15.0})
        v = lambda i, odd, valor: model.validate_ticket("S", [{"id": i, "odd": odd}], valor, CFG, prior)  # noqa: E731
        self.assertEqual(v("champ:7", 2.63, 40), [])           # 60 + 40 = 100
        self.assertTrue(v("champ:7", 2.63, 41))
        self.assertEqual(v("final:7", 1.5, 100), [])           # a antiga já foi liquidada
        self.assertEqual(v("final:2", 1.5, 100), [])           # era de outra pessoa
        self.assertTrue(v("hc:15:5:6:5:-12.5", 1.85, 90))      # mesma seleção com linha diferente soma (15 + 90)
        self.assertEqual(v("hc:15:5:6:5:-12.5", 1.85, 85), [])
        multi = [{"id": "champ:7", "odd": 2.63}, {"id": "tloser:9", "odd": 2.5}]
        self.assertTrue(model.validate_ticket("M", multi, 45, CFG, prior))   # 60 + 45 passa de 100 no champ:7
        self.assertEqual(model.validate_ticket("M", multi, 40, CFG, prior), [])

    def test_several_singles_use_each_odd(self):
        legs = [{"id": "champ:7", "odd": 2.63}, {"id": "tloser:9", "odd": 7.0}]
        self.assertEqual(model.validate_ticket("S", legs, 50, CFG), [])
        self.assertEqual(len(model.validate_ticket("S", legs, 60, CFG)), 1)


class Multiples(unittest.TestCase):
    def test_odd_is_product(self):
        self.assertEqual(model.multi_odd([1.59, 1.65]), 2.62)
        self.assertEqual(model.multi_odd([2.0, 3.0, 1.5]), 9.0)

    def test_limit_uses_combined_odd(self):
        legs = [{"id": "ml:15:5:6:5", "odd": 2.5}, {"id": "ml:15:3:1:3", "odd": 2.5}]  # 6,25
        self.assertEqual(model.validate_ticket("M", legs, 50, CFG), [])
        self.assertTrue(model.validate_ticket("M", legs, 51, CFG))
        legs.append({"id": "pts:15:7:o:112.5", "odd": 1.85})  # 11,56
        self.assertTrue(model.validate_ticket("M", legs, 21, CFG))
        self.assertEqual(model.validate_ticket("M", legs, 20, CFG), [])

    def test_max_legs(self):
        ids = ["pts:15:7:o:115.5", "pts:15:2:u:112.5", "pts:15:8:o:101.5", "pts:15:5:u:110.5", "pts:15:6:u:96.5"]
        legs = [{"id": i, "odd": 1.85} for i in ids]
        self.assertEqual(CFG["max_multi_legs"], 4)
        self.assertEqual(model.validate_ticket("M", legs[:4], 5, CFG), [])
        self.assertTrue(any("no máximo 4" in e for e in model.validate_ticket("M", legs, 5, CFG)))
        self.assertEqual(model.validate_ticket("S", legs, 5, CFG), [])  # simples não tem esse teto

    def test_needs_two_legs(self):
        self.assertTrue(model.validate_ticket("M", [{"id": "champ:7", "odd": 2.0}], 10, CFG))

    def test_conflicts(self):
        c = model.conflict
        self.assertTrue(c("ml:15:5:6:5", "tot:15:5:6:o:199.5"))      # mesmo jogo
        self.assertTrue(c("ml:15:5:6:5", "pts:15:5:o:113.5"))        # mesmo time
        self.assertTrue(c("ml:15:5:6:5", "champ:5"))                 # mesmo time, longo prazo
        self.assertTrue(c("champ:7", "final:2"))                     # mesma chave no longo prazo
        self.assertTrue(c("hi:15:7", "hi:15:2"))                     # mesmo mercado
        self.assertTrue(c("sp:any_ge:15:140:y", "champ:7"))          # especial envolve todos
        self.assertFalse(c("ml:15:5:6:5", "ml:15:3:1:3"))            # jogos diferentes
        self.assertFalse(c("champ:7", "tloser:9"))                   # chaves diferentes
        self.assertTrue(c("texact:4-9", "tloser:10"))                # mesma chave do toilet
        self.assertFalse(c("texact:4-9", "exact:2-5"))               # final do toilet + final do playoff
        self.assertFalse(c("pts:15:7:o:112.5", "pts:15:2:u:92.5"))
        bad = [{"id": "ml:15:5:6:5", "odd": 1.5}, {"id": "champ:5", "odd": 6.0}]
        self.assertTrue(model.validate_ticket("M", bad, 10, CFG))


class TicketCode(unittest.TestCase):
    def test_roundtrip(self):
        legs = [{"id": "hc:15:5:6:5:-26.5", "odd": 1.83}, {"id": "tloser:9", "odd": 2.72}]
        code = model.encode_ticket("M", 20, "Zé do Pão", legs)
        t = model.decode_ticket(code)
        self.assertEqual(t, {"tipo": "M", "valor": 20.0, "apelido": "Zé do Pão", "legs": legs})

    def test_tampering_is_detected(self):
        code = model.encode_ticket("S", 50, "x", [{"id": "champ:7", "odd": 2.63}])
        body = code[4:].rsplit("-", 1)
        broken = "FDH-" + body[0][:-2] + ("A" if body[0][-2] != "A" else "B") + body[0][-1] + "-" + body[1]
        with self.assertRaises(ValueError):
            model.decode_ticket(broken)


class Pricing(unittest.TestCase):
    def test_margin(self):
        self.assertEqual(model.to_odd(0.5 * 1.08, CFG), 1.85)
        self.assertEqual(model.to_odd(0.9999 * 1.08, CFG), 1.01)
        self.assertEqual(model.to_odd(0.001, CFG), 50.0)

    def test_half_line(self):
        self.assertEqual(model.half_line(6.47), 6.5)
        self.assertEqual(model.half_line(5.9), 5.5)
        self.assertEqual(model.half_line(0.1), 0.5)
        self.assertEqual(model.half_line(201.2), 201.5)

    def test_exposure_moves_odds_and_keeps_margin(self):
        qs = [0.54, 0.54]
        self.assertEqual(model.adjust_for_exposure(qs, [0, 0], CFG), qs)
        out = model.adjust_for_exposure(qs, [200, 0], CFG)  # R$ 200 líquidos -> 4 pontos
        self.assertAlmostEqual(out[0], 0.58)
        self.assertAlmostEqual(out[1], 0.50)
        self.assertGreaterEqual(sum(out), 1.08 - 1e-9)
        out = model.adjust_for_exposure(qs, [5000, 0], CFG)  # teto de 10 pontos
        self.assertAlmostEqual(out[0], 0.64)
        self.assertAlmostEqual(out[1], 0.44)
        out = model.adjust_for_exposure([0.02, 0.6, 0.46], [0, 0, 900], CFG)  # piso não deixa a margem cair
        self.assertGreaterEqual(sum(out), 1.08 - 1e-9)
        out = model.adjust_for_exposure([0.9755, 0.1045], [115, 0], CFG)  # favorito bate no teto de 0,99
        self.assertGreaterEqual(sum(out), 1.08 - 1e-9)
        self.assertLessEqual(max(out), 0.99)

    def test_rounding_never_eats_margin(self):
        for q in (0.5746, 0.5054, 0.3333, 0.123):
            self.assertGreaterEqual(1 / model.to_odd(q, CFG), q - 1e-9)

    def test_exposure_counts_multi_legs_and_ignores_settled(self):
        bets = [
            {"status": "confirmada", "valor": 10, "pernas": [{"id": "hc:15:5:6:5:-26.5", "odd": 2.0}, {"id": "champ:7", "odd": 3.0}]},
            {"status": "confirmada", "valor": 5, "pernas": [{"id": "hc:15:5:6:5:-24.5", "odd": 1.8}]},
            {"status": "perdeu", "valor": 100, "pernas": [{"id": "champ:7", "odd": 3.0}]},
        ]
        exp = model.exposure_by_side(bets)
        self.assertAlmostEqual(exp["hc:15:5:6:5"], 29.0)  # linhas diferentes somam no mesmo lado
        self.assertAlmostEqual(exp["champ:7"], 30.0)


class Settlement(unittest.TestCase):
    def setUp(self):
        raw = WinnersBracket.RAW
        self.pm = model.normalize_bracket(raw)
        self.tm = model.toilet_bracket({6: 3, 7: 1, 8: 4, 9: 10, 10: 9})
        self.seeds = {"7": 1, "2": 2, "8": 3, "5": 4, "6": 5, "3": 6, "1": 7, "4": 8, "10": 9, "9": 10}
        self.w15 = {1: 80.0, 2: 95.0, 3: 120.0, 4: 110.0, 5: 113.5, 6: 90.0, 7: 141.0, 8: 100.0, 9: 99.0, 10: 65.0}

    def facts(self, **weeks):
        return model.build_facts({int(k[1:]): v for k, v in weeks.items()}, self.pm, self.tm, 15)

    def test_week_markets(self):
        f = self.facts(w15=self.w15)
        s = lambda i: model.settle_selection(i, f, self.seeds)  # noqa: E731
        self.assertEqual(s("ml:15:5:6:5"), "ganhou")
        self.assertEqual(s("ml:15:5:6:6"), "perdeu")
        self.assertEqual(s("hc:15:5:6:5:-26.5"), "perdeu")   # ganhou por 23,5
        self.assertEqual(s("hc:15:5:6:6:+26.5"), "ganhou")
        self.assertEqual(s("hc:15:5:6:5:-22.5"), "ganhou")
        self.assertEqual(s("tot:15:5:6:o:199.5"), "ganhou")  # 203,5
        self.assertEqual(s("tot:15:5:6:u:199.5"), "perdeu")
        self.assertEqual(s("mg:15:5:6:10-25"), "ganhou")
        self.assertEqual(s("mg:15:5:6:25-40"), "perdeu")
        self.assertEqual(s("mg:15:3:1:40-"), "ganhou")
        self.assertEqual(s("pts:15:7:o:116.5"), "ganhou")
        self.assertEqual(s("hi:15:7"), "ganhou")
        self.assertEqual(s("lo:15:10"), "ganhou")
        self.assertEqual(s("lo:15:1"), "perdeu")
        self.assertEqual(s("sp:any_ge:15:140:y"), "ganhou")
        self.assertEqual(s("sp:any_ge:15:150:y"), "perdeu")
        self.assertEqual(s("sp:any_lt:15:70:n"), "perdeu")
        self.assertEqual(s("sp:toilet_gt_playoff:15:y"), "ganhou")  # 120 x 113,5
        self.assertIsNone(s("ml:16:7:5:7"))
        self.assertIsNone(s("champ:7"))
        self.assertEqual(s("champ:6"), "perdeu")   # eliminado na 1ª rodada
        self.assertIsNone(s("tloser:1"))
        self.assertIsNone(s("texact:4-9"))

    def test_long_term(self):
        w16 = {**self.w15, 7: 90.0, 5: 110.0, 2: 130.0, 8: 70.0, 9: 60.0, 1: 100.0, 4: 70.0, 10: 95.0}
        w17 = {**self.w15, 5: 100.0, 2: 125.0, 7: 99.0, 8: 98.0, 9: 85.0, 4: 60.0}
        f = self.facts(w15=self.w15, w16=w16, w17=w17)
        s = lambda i: model.settle_selection(i, f, self.seeds)  # noqa: E731
        self.assertEqual(f["playoff"]["champion"], 2)
        self.assertEqual(f["toilet"]["loser"], 4)             # henri perdeu a semi e a final do toilet
        self.assertEqual(sorted(f["toilet"]["finalists"]), [4, 9])
        self.assertEqual(s("champ:2"), "ganhou")
        self.assertEqual(s("final:5"), "ganhou")
        self.assertEqual(s("final:7"), "perdeu")
        self.assertEqual(s("third:7"), "ganhou")
        self.assertEqual(s("exact:2-5"), "ganhou")
        self.assertEqual(s("tloser:4"), "ganhou")
        self.assertEqual(s("tfinal:1"), "perdeu")             # ganhou na semi, está livre
        self.assertEqual(s("texact:4-9"), "ganhou")           # final do toilet foi henri x herbert
        self.assertEqual(s("texact:1-4"), "perdeu")
        self.assertEqual(s("sp:champ_seed12:y"), "ganhou")
        self.assertEqual(s("sp:champ_r1:y"), "perdeu")
        self.assertEqual(s("sp:final_margin_lt:10:n"), "ganhou")
        self.assertEqual(s("sp:champ_final_ge:120:y"), "ganhou")
        self.assertEqual(s("sp:tloser_final_lt:80:y"), "ganhou")

    def test_bets(self):
        f = self.facts(w15=self.w15)
        single = {"status": "confirmada", "valor": 50, "odd": 1.15, "pernas": [{"id": "ml:15:5:6:5", "odd": 1.15, "status": "aberta"}]}
        self.assertTrue(model.settle_bet(single, f, self.seeds))
        self.assertEqual((single["status"], single["retorno"]), ("ganhou", 57.5))
        multi = {"status": "confirmada", "valor": 10, "odd": 3.0, "pernas": [
            {"id": "ml:15:5:6:5", "odd": 1.5, "status": "aberta"}, {"id": "champ:7", "odd": 2.0, "status": "aberta"}]}
        self.assertFalse(model.settle_bet(multi, f, self.seeds))  # uma perna ainda em aberto
        self.assertEqual(multi["pernas"][0]["status"], "ganhou")
        self.assertEqual(multi["status"], "confirmada")
        lost = {"status": "confirmada", "valor": 10, "odd": 3.0, "pernas": [
            {"id": "ml:15:5:6:6", "odd": 1.5, "status": "aberta"}, {"id": "champ:7", "odd": 2.0, "status": "aberta"}]}
        self.assertTrue(model.settle_bet(lost, f, self.seeds))    # perdeu uma perna: já era
        self.assertEqual((lost["status"], lost["retorno"]), ("perdeu", 0.0))


if __name__ == "__main__":
    unittest.main()
