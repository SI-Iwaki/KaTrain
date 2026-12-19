"""「序盤の劣勢」の手の選び方を変えて自己対局で比べる（本体は変えず enigma_deficit_pick だけを差し替える）。

使い方: PYTHONIOENCODING=utf-8 PYTHONPATH=. python <このファイル> run --size 19 --arm OLD=enigma19plus --arm NEW=enigma19plus:enigma19plus_deficit_rule=1 ...
計測用の設定キー（接頭辞 enigma19plus_・本体には無い）:
  deficit_rule  0 = 比較の基準（下の OLD）、1 = 9段 5% 以上・1 手の損 15 目まで（6 目超は 10% 以上）、2 = 1 ＋ 最善手の罠の E が 2 目未満なら見送らない、
                3 = OLD のまま 1 手の損だけ 15 目まで（6 目超は 10% 以上）、4 = 3 ＋ 最善手の罠の E が 2 目未満なら見送らない
"""
import os
import sys

os.environ["KIVY_NO_ARGS"] = "1"
import katrain.core.ai as ai

C = ai.Enigma19PlusStrategy
C.SETTING_DEFAULTS = {**C.SETTING_DEFAULTS, "deficit_rule": 0}
_generate = C._generate_move


def make_pick(min_hp, max_loss, trap_e, hard):
    def pick(entries, best_gtp, limit):
        eps = 1e-9
        best = next((c for c in entries if c["gtp"] == best_gtp), None)
        if best is None or best["e"] >= trap_e:
            return None, []

        def natural(c):
            if c["own_hp"] >= min_hp - eps:
                return c["loss"] <= 6.0 + eps or c["own_hp"] >= 0.10 - eps
            return hard and c["loss"] <= 6.0 + eps and c["own_hp"] >= 0.05 - eps and c["find"] <= 0.5 + eps and c["e"] >= max(0.5, 0.3 * c["loss"], best["e"]) - eps

        ok = [c for c in entries if c["gtp"] != best_gtp and 0.3 - eps <= c["loss"] <= max_loss + eps and c["lead"] >= -limit - eps and natural(c)]
        guarded = []
        if best["own_hp"] >= 0.5 - eps:
            guarded = [c for c in ok if c["own_hp"] < 0.15 - eps]
            ok = [c for c in ok if c["own_hp"] >= 0.15 - eps]
        return max(ok, key=lambda c: c["loss"] + 0.5 * c["e"], default=None), guarded

    return pick


PICKS = {0: make_pick(0.10, 6.0, 1.0, True), 1: make_pick(0.05, 15.0, 1.0, False), 2: make_pick(0.05, 15.0, 2.0, False),
         3: make_pick(0.10, 15.0, 1.0, True), 4: make_pick(0.10, 15.0, 2.0, True)}


def generate(self):
    ai.enigma_deficit_pick = PICKS[int(self._setting("deficit_rule") or 0)]
    return _generate(self)


C._generate_move = generate

if __name__ == "__main__":
    from katrain_debug import selfplay

    sys.exit(selfplay.main())
