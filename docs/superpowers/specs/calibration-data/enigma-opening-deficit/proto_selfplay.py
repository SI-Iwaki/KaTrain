"""「自然な手で序盤に劣勢になる」試作を難解＋19路に差し込んで自己対局ハーネスを走らせる（本体のコードは変えない）。

使い方: PYTHONIOENCODING=utf-8 PYTHONPATH=. python <このファイル> run --size 19 --arm A=enigma19plus --arm T=enigma19plus:enigma19plus_deficit_until=50 ...
（引数は katrain_debug.selfplay と同じ）。試作の設定キー（接頭辞 enigma19plus_）:
  deficit_until   窓（手数未満・0=OFF）           deficit_hold  リードがこれ以下なら払わない（目・正の数で −hold）
  deficit_floor   応じられた後の最大ビハインド（目）  deficit_min_hp 打つ手の 9段 humanPolicy の下限
  deficit_plain   1 なら難しい手が無く最善手も罠でない手番で、難しくない自然な損の手（hp >= 10%・損 4 目まで）も打つ
  deficit_big     1 なら選び方を「損 + 0.5×E」の最大にする（hard/plain の段分けなし）。難しくない手は 9段 hp >= deficit_soft_hp、
                  最善手の E が deficit_best_e 以上（＝最善手が大きい罠）の手番は見送り、損は deficit_max_loss まで
  deficit_break   4 手目からこの手数未満の間、最善手の代わりに損 0.3〜1.0 目の自然な手を打つ（定石を外す）。0=OFF
"""
import os
import sys

os.environ["KIVY_NO_ARGS"] = "1"
import katrain.core.ai as ai
from katrain.core.sgf_parser import Move

C = ai.STRATEGY_REGISTRY[ai.AI_ENIGMA_19_PLUS] if hasattr(ai, "AI_ENIGMA_19_PLUS") else ai.Enigma19PlusStrategy
C.SETTING_DEFAULTS = {**C.SETTING_DEFAULTS, "deficit_until": 0, "deficit_hold": 3.0, "deficit_floor": 5.0, "deficit_min_hp": 0.05,
                      "deficit_plain": 0, "deficit_break": 0, "deficit_big": 0, "deficit_soft_hp": 0.10, "deficit_best_e": 99.0, "deficit_max_loss": 6.0}
COLS = "ABCDEFGHJKLMNOPQRST"
ALL = [f"{c}{r}" for c in COLS for r in range(1, 20)]
orig = C._generate_move


def entries(self, player, min_hp):
    """（最善手のエントリ, 自然な手のエントリ）。最善手が 9段のほぼ必ず打つ手なら None。"""
    cands = self.cn.candidate_moves
    best = cands[0]["move"] if cands else "pass"
    if best == "pass":
        return None
    a = self._run_query("Deficit hp", include_policy=True, ownership=False, visits=ai.ENIGMA9_HP_CHILD_VISITS,
                        extra_settings={"humanSLProfile": ai.ENIGMA9_HUMAN_PROFILE, "ignorePreRootHistory": False})
    if not a or "humanPolicy" not in a:
        return None
    hp = ai.enigma9_hp_lookup(a["humanPolicy"], self.game.board_size)
    if hp(best) >= ai.ENIGMA9_NATURAL_FORCED_HP:
        return None
    nat = sorted([m for m in ALL if m != best and hp(m) >= min_hp], key=lambda m: -hp(m))[:10]
    if not nat:
        return None
    probes, _ = self._probe_children([best] + nat, player)
    opp, out = "W" if player == "B" else "B", []
    blead = None
    for m in [best] + nat:
        p = probes.get(m) or {}
        lead, wr = ai.enigma9_verified_metrics(p.get("clean"), player)
        if lead is None or not p.get("hp") or "humanPolicy" not in p["hp"]:
            if m == best:
                return None
            continue
        blead = lead if m == best else blead
        replies, _b = ai.enigma9_reply_table(p["clean"]["moveInfos"], opp)
        h = ai.enigma9_hp_lookup(p["hp"]["humanPolicy"], self.game.board_size)
        e, _c = ai.enigma9_expected_punish(replies, h)
        out.append({"m": m, "hp": hp(m), "loss": blead - lead, "lead": lead, "wr": wr, "e": e, "find": ai.enigma9_reply_findability(replies, h)})
    return out[0], out[1:]


def deficit_move(self):
    d, until, brk = self.cn.depth, int(self._setting("deficit_until") or 0), int(self._setting("deficit_break") or 0)
    if not (d < until or 4 <= d < brk):
        return None
    self._cancel_ponder()
    self.ring_decision = {"kind": "best", "trap": False}
    self.wait_for_analysis()
    player = self.cn.next_player
    lead = ((self.cn.analysis.get("root") or {}).get("scoreLead") or 0.0) * (1 if player == "B" else -1)
    floor, hold = float(self._setting("deficit_floor")), float(self._setting("deficit_hold"))
    if lead <= -hold:
        self._log(f"Deficit: hold (lead {lead:.2f})")
        return None
    r = entries(self, player, float(self._setting("deficit_min_hp")))
    if r is None:
        return None
    best, nat = r
    pick = kind = None
    if 4 <= d < brk:
        ok = [c for c in nat if 0.3 <= c["loss"] <= 1.0]
        pick, kind = max(ok, key=lambda c: (c["e"], c["loss"]), default=None), "break"
    if d < until and int(self._setting("deficit_big") or 0):
        ok = [c for c in nat if 0.3 <= c["loss"] <= float(self._setting("deficit_max_loss")) and c["lead"] >= -floor
              and (c["hp"] >= float(self._setting("deficit_soft_hp")) or (c["find"] <= 0.5 and c["e"] >= max(0.5, 0.3 * c["loss"], best["e"])))]
        if d >= 4 and best["e"] < float(self._setting("deficit_best_e")):
            pick, kind = max(ok, key=lambda c: c["loss"] + 0.5 * c["e"], default=None), "big"
    elif pick is None and d < until:
        ok = [c for c in nat if 0.5 <= c["loss"] <= 6.0 and c["lead"] >= -floor]
        hard = [c for c in ok if c["find"] <= 0.5 and c["e"] >= max(0.5, 0.3 * c["loss"], best["e"])]  # 損に見合う難しさ・最善手より易しくしない
        pick, kind = max(hard, key=lambda c: c["e"], default=None), "hard"
        if pick is None and best["e"] < ai.ENIGMA9_NATURAL_TRAP_E and int(self._setting("deficit_plain") or 0):
            plain = [c for c in ok if c["hp"] >= 0.10 and c["loss"] <= 4.0]
            pick, kind = max(plain, key=lambda c: c["loss"], default=None), "plain"
    if pick is None:
        self._log(f"Deficit: none (lead {lead:.2f}, natural {len(nat)})")
        return None
    self._log(f"Deficit: played {pick['m']} ({kind}, lead {lead:.2f} -> {pick['lead']:.2f}, vloss={pick['loss']:.2f}, E={pick['e']:.2f}, "
              f"find_hp={pick['find']:.3f}, own_hp={pick['hp']:.3f}) instead of {best['m']} (hp {best['hp']:.3f}, E={best['e']:.2f})")
    self.ring_decision = {"kind": "deficit", "trap": kind == "hard"}
    return Move.from_gtp(pick["m"], player=player), f"{self.LABEL}: deficit {kind} {pick['m']}"


def generate(self):
    return deficit_move(self) or orig(self)


C._generate_move = generate

from katrain_debug.selfplay import main

if __name__ == "__main__":
    main(sys.argv[1:])
