"""難解＋13路・19路の「序盤の劣勢」（spec 2026-12-19-enigma-opening-deficit-design.md・KataGo/Kivy 不要）。

窓の中で 9段も打つ損な手をわざと選ぶ。既定 OFF（追加クエリ 0 本）・9路には無い・歯止め＝最善手が 9段の本命
（50% 以上）の手番では 15% 未満の手へ替えない。リードの多さでは止めない。
"""

import importlib.util
import types
from pathlib import Path

import pytest

import katrain.core.ai as ai_mod
from katrain.core.ai import (
    Enigma9PlusStrategy,
    Enigma9Strategy,
    Enigma13PlusStrategy,
    Enigma13Strategy,
    Enigma19PlusStrategy,
    Enigma19Strategy,
    enigma_deficit_pick,
    enigma_deficit_swap_pick,
)
from katrain.core.constants import AI_OPTION_VALUES
from katrain.core.sgf_parser import Move

_spec = importlib.util.spec_from_file_location(
    "_enigma_best_reduction_helpers_od", Path(__file__).with_name("test_ai_enigma_best_reduction.py")
)
H = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(H)

P = "enigma19plus_"
ON = {P + "opening_deficit_until_move": 50}


def entry(gtp, loss, own_hp, e=0.2, find=0.8, best_lead=0.0):
    return {"gtp": gtp, "loss": loss, "lead": best_lead - loss, "own_hp": own_hp, "e": e, "find": find}


class TestPick:
    BEST = entry("Q16", 0.0, 0.30)

    def pick(self, *alts, best=None, limit=5.0):
        c, guarded = enigma_deficit_pick([best or self.BEST, *alts], "Q16", limit)
        return c and c["gtp"], [g["gtp"] for g in guarded]

    def test_prefers_the_bigger_loss_then_expected_punish(self):
        assert self.pick(entry("C3", 1.0, 0.2), entry("D4", 2.0, 0.2)) == ("D4", [])
        assert self.pick(entry("C3", 1.8, 0.2, e=1.0), entry("D4", 2.0, 0.2, e=0.2)) == ("C3", [])

    def test_loss_band_is_inclusive(self):
        assert self.pick(entry("C3", 0.29, 0.2))[0] is None
        assert self.pick(entry("C3", 0.3, 0.2))[0] == "C3"
        assert self.pick(entry("C3", 15.0, 0.2), limit=25.0)[0] == "C3"
        assert self.pick(entry("C3", 15.1, 0.2), limit=25.0)[0] is None

    def test_max_loss_argument_lowers_the_cap(self):
        """13路は 1 手の上限が 8 目（19路は 15 目）。"""
        assert (Enigma13PlusStrategy.DEFICIT_MAX_LOSS, Enigma19PlusStrategy.DEFICIT_MAX_LOSS) == (8.0, 15.0)
        for loss, want in ((8.0, "C3"), (8.1, None)):
            c, _ = enigma_deficit_pick([self.BEST, entry("C3", loss, 0.2)], "Q16", 25.0, 8.0)
            assert (c and c["gtp"]) == want

    def test_limit_is_the_lead_after_the_move(self):
        assert self.pick(entry("C3", 5.1, 0.2))[0] is None
        assert self.pick(entry("C3", 5.0, 0.2))[0] == "C3"
        # 大きいリードから払うのは止めない（ユーザーの決定）
        big = entry("Q16", 0.0, 0.30, best_lead=12.0)
        assert self.pick(entry("C3", 5.1, 0.2, best_lead=12.0), best=big)[0] == "C3"

    def test_rare_move_needs_a_hard_reply_worth_the_loss(self):
        assert self.pick(entry("C3", 1.0, 0.09))[0] is None
        assert self.pick(entry("C3", 1.0, 0.09, e=0.6, find=0.4))[0] == "C3"
        assert self.pick(entry("C3", 1.0, 0.09, e=0.6, find=0.6))[0] is None  # 受けが易しい
        assert self.pick(entry("C3", 3.0, 0.09, e=0.6, find=0.4))[0] is None  # 損に見合わない
        assert self.pick(entry("C3", 1.0, 0.04, e=0.9, find=0.1))[0] is None  # 9段がまず打たない

    def test_losses_over_six_points_need_a_natural_move(self):
        assert self.pick(entry("C3", 6.0, 0.09, e=3.0, find=0.1), limit=25.0)[0] == "C3"
        assert self.pick(entry("C3", 6.1, 0.09, e=3.0, find=0.1), limit=25.0)[0] is None
        assert self.pick(entry("C3", 6.1, 0.10), limit=25.0)[0] == "C3"

    def test_best_move_that_is_a_big_trap_is_kept(self):
        assert self.pick(entry("C3", 1.0, 0.2), best=entry("Q16", 0.0, 0.30, e=2.0))[0] is None
        # 中くらいの罠なら損な手を優先する（ユーザーの決定 2026-12-20）
        assert self.pick(entry("C3", 1.0, 0.2), best=entry("Q16", 0.0, 0.30, e=1.9))[0] == "C3"

    def test_guard_drops_rare_moves_when_most_9d_play_the_best_move(self):
        best = entry("Q16", 0.0, 0.50)
        assert self.pick(entry("C3", 2.0, 0.14), best=best) == (None, ["C3"])
        assert self.pick(entry("C3", 2.0, 0.14), entry("D4", 1.0, 0.15), best=best) == ("D4", ["C3"])
        assert self.pick(entry("C3", 2.0, 0.14), best=entry("Q16", 0.0, 0.49)) == ("C3", [])

    def test_pass_and_missing_best(self):
        assert self.pick(entry("pass", 1.0, 0.9))[0] is None
        assert enigma_deficit_pick([entry("C3", 1.0, 0.2)], "Q16", 5.0) == (None, [])


class TestSwapPick:
    """最善手を、受けにくさを落とさずに替えられる自然な手へ替える（spec §8）。"""

    def pick(self, *alts, lead=20.0, best_hp=0.30, best_e=4.0):
        best = entry("Q16", 0.0, best_hp, e=best_e, find=0.05, best_lead=lead)
        c = enigma_deficit_swap_pick([best, *alts], "Q16")
        return c and c["gtp"]

    def test_a_free_natural_move_whose_reply_is_not_easier(self):
        assert self.pick(entry("C3", 0.2, 0.2, e=1.2, find=0.9), best_e=1.0) == "C3"
        assert self.pick(entry("C3", 0.2, 0.2, e=1.1, find=0.1), best_e=1.0) is None  # 損を引くと最善手に届かない
        assert self.pick(entry("C3", -0.5, 0.2, e=0.6, find=0.9), best_e=1.0) == "C3"  # 最善手より良い手はそのぶん足す
        assert self.pick(entry("C3", 0.3, 0.2, e=1.9, find=0.1), best_e=1.0) is None  # 損な手は enigma_deficit_pick の担当
        assert self.pick(entry("C3", 0.0, 0.14, e=1.2), best_e=1.0, best_hp=0.5) is None

    def test_a_free_natural_move_when_the_best_move_is_no_trap(self):
        assert self.pick(entry("C3", 0.29, 0.2, e=0.3, find=1.0), best_e=0.49) == "C3"
        assert self.pick(entry("C3", 0.29, 0.2, e=0.28, find=1.0), best_e=0.49) is None  # 受けが易しくなりすぎる
        assert self.pick(entry("C3", 0.29, 0.2, e=0.4, find=1.0), best_e=0.5) is None
        assert self.pick(entry("C3", 0.3, 0.2, e=0.3, find=1.0), best_e=0.49) is None

    def test_a_big_trap_is_swapped_only_for_another_big_trap(self):
        alt = entry("C3", 1.0, 0.2, e=2.1, find=0.25)
        assert self.pick(alt, best_e=3.0) == "C3" and self.pick(alt, best_e=2.0) == "C3"
        assert self.pick(alt, best_e=1.9) is None
        assert self.pick(alt, best_e=3.1) is None  # 罠が 3 割を超えて小さくなる
        assert self.pick(entry("C3", 1.0, 0.2, e=1.9, find=0.1), best_e=2.0) is None
        assert self.pick(entry("C3", 1.0, 0.2, e=3.0, find=0.26)) is None  # 正しい受けが見つけやすい

    def test_a_big_loss_needs_a_winning_lead(self):
        assert self.pick(entry("C3", 10.0, 0.2, e=3.0, find=0.1), lead=15.0) == "C3"
        assert self.pick(entry("C3", 10.1, 0.2, e=3.0, find=0.1), lead=15.0) is None
        assert self.pick(entry("C3", 2.1, 0.2, e=3.0, find=0.1), lead=14.9) is None
        assert self.pick(entry("C3", 2.0, 0.2, e=3.0, find=0.1), lead=-5.0) == "C3"

    def test_max_loss_argument_also_caps_the_winning_swap(self):
        best = entry("Q16", 0.0, 0.30, e=4.0, find=0.05, best_lead=20.0)
        for loss, want in ((8.0, "C3"), (8.1, None)):
            c = enigma_deficit_swap_pick([best, entry("C3", loss, 0.2, e=3.0, find=0.1)], "Q16", 8.0)
            assert (c and c["gtp"]) == want

    def test_the_move_must_be_natural(self):
        assert self.pick(entry("C3", 1.0, 0.09, e=5.0, find=0.1)) is None
        assert self.pick(entry("C3", 1.0, 0.14, e=5.0, find=0.1), best_hp=0.50) is None
        assert self.pick(entry("C3", 1.0, 0.15, e=5.0, find=0.1), best_hp=0.50) == "C3"
        assert self.pick(entry("C3", 1.0, 0.30, e=5.0, find=0.1), best_hp=0.70) is None  # 9段のほぼ必ず打つ手

    def test_order_is_the_trap_minus_the_loss_then_the_most_natural(self):
        a, b = entry("C3", 5.0, 0.4, e=6.0, find=0.1), entry("D4", 0.5, 0.2, e=3.0, find=0.1)
        assert self.pick(a, b) == "D4"
        # 差が 0.3 目以内なら 9段がいちばん打つ手。損がマイナス（最善手より良い）でも加点しない
        assert self.pick(entry("C3", 0.0, 0.2, e=3.3, find=0.1), entry("D4", 0.0, 0.3, e=3.0, find=0.1)) == "D4"
        assert self.pick(entry("C3", 0.0, 0.2, e=3.4, find=0.1), entry("D4", -1.0, 0.3, e=3.0, find=0.1)) == "C3"

    def test_missing_entries(self):
        assert enigma_deficit_swap_pick([], "Q16") is None
        assert self.pick(entry("pass", 0.0, 0.9, e=9.0, find=0.0)) is None


class TestSettings:
    def test_13plus_and_19plus_have_the_keys_and_defaults_match_the_gui(self):
        for cls in (Enigma13PlusStrategy, Enigma19PlusStrategy):
            assert cls.DEFICIT_DEFAULTS == {
                "opening_deficit_until_move": 0,
                "opening_deficit_stop": 3.0,
                "opening_deficit_limit": 5.0,
            }
            for k, v in cls.DEFICIT_DEFAULTS.items():
                assert cls.SETTING_DEFAULTS[k] == v
                assert v in H._plain(AI_OPTION_VALUES[f"{cls.KEY_PREFIX}_{k}"]), (cls.__name__, k)
        keys = {k.split("_")[0] for k in AI_OPTION_VALUES if "opening_deficit" in k}
        assert keys == {"enigma9plus", "enigma13plus", "enigma19plus"}

    def test_9plus_has_smaller_defaults(self):
        """9路は 2 目の劣勢で勝率が約 10% まで落ちるので、止める劣勢・許す劣勢の既定値が小さい（窓は同じく OFF）。"""
        assert Enigma9PlusStrategy.DEFICIT_DEFAULTS == {
            "opening_deficit_until_move": 0,
            "opening_deficit_stop": 1.0,
            "opening_deficit_limit": 2.0,
        }
        for k, v in Enigma9PlusStrategy.DEFICIT_DEFAULTS.items():
            assert Enigma9PlusStrategy.SETTING_DEFAULTS[k] == v
            assert v in H._plain(AI_OPTION_VALUES[f"enigma9plus_{k}"]), k

    def test_other_boards_and_the_base_never_fire(self):
        for cls in (Enigma9Strategy, Enigma13Strategy, Enigma19Strategy):
            assert H._stub(cls, ON)._opening_deficit_move("B") is None, cls.__name__
            assert H._stub(cls, ON)._deficit_swap("Q16", "B") is None, cls.__name__


# 子局面ごとの (打った後のリード, 勝率, E, find)。最善手 Q16 のリード 0.5 が基準
TABLE = {"Q16": (0.5, 0.52, 0.2, 0.8), "C3": (-1.5, 0.35, 0.3, 0.7), "D4": (-0.5, 0.45, 0.1, 0.9)}
HP = {"Q16": 0.40, "C3": 0.20, "D4": 0.30, "K10": 0.01}


def make(monkeypatch, settings, *, depth=20, lead=0.5, hp=HP, table=TABLE, cls=Enigma19PlusStrategy, player="W"):
    H._install_scores(monkeypatch, table)
    logs, queries = [], []
    node = types.SimpleNamespace(
        next_player=player,
        player="B" if player == "W" else "W",
        depth=depth,
        move=None,
        analysis_complete=True,
        analysis={"root": {"scoreLead": lead if player == "B" else -lead}},
        candidate_moves=[{"move": "Q16", "pointsLost": 0.0, "relativePointsLost": 0.0, "visits": 500, "winrate": 0.5}],
    )
    game = types.SimpleNamespace(
        katrain=types.SimpleNamespace(log=lambda m, *a, **k: logs.append(str(m))),
        current_node=node,
        board_size=(cls.BOARD_LEN, cls.BOARD_LEN),
        board_watch_active=False,
    )
    s = cls(game, settings)
    array = H._hp_array(cls.BOARD_LEN, hp)

    def run_query(label, **kw):
        queries.append(label)
        return {"humanPolicy": array}

    def probe(gtps, _player, parent_hp=False):
        queries.append(list(gtps))
        return {g: {"clean": {"moveInfos": [{"tag": g}], "tag": g}, "hp": {"humanPolicy": array}} for g in gtps}, None

    s._run_query, s._probe_children = run_query, probe
    return s, logs, queries


class TestHook:
    def test_off_outside_the_window_and_far_behind_cost_no_query(self, monkeypatch):
        for settings, kw in (
            ({}, {}),
            (ON, {"depth": 3}),
            (ON, {"depth": 50}),
            (ON, {"lead": -3.0}),
        ):
            s, _logs, queries = make(monkeypatch, settings, **kw)
            assert s._opening_deficit_move("W") is None and queries == []

    @pytest.mark.parametrize("player", ["B", "W"])
    def test_plays_the_natural_losing_move(self, monkeypatch, player):
        s, logs, queries = make(monkeypatch, ON, player=player)
        s.ring_decision = None
        move, reason = s._opening_deficit_move(player)
        assert move.gtp() == "C3" and move.player == player and "opening deficit move C3" in reason
        assert queries == ["Deficit hp", ["Q16", "D4", "C3"]]  # hp 1% の K10 は調べない
        assert any("Deficit: played C3 (natural, lead 0.50 -> -1.50, vloss=2.00," in m for m in logs)
        assert s.ring_decision == {"kind": "deficit", "trap": False}

    def test_big_lead_is_still_spent(self, monkeypatch):
        table = {"Q16": (12.0, 0.95, 0.2, 0.8), "C3": (8.0, 0.9, 0.3, 0.7), "D4": (11.8, 0.95, 0.1, 0.9)}
        s, _logs, _q = make(monkeypatch, ON, lead=12.0, table=table)
        assert s._opening_deficit_move("W")[0].gtp() == "C3"

    def test_limit_setting(self, monkeypatch):
        s, _logs, _q = make(monkeypatch, {**ON, P + "opening_deficit_limit": 1.0})
        assert s._opening_deficit_move("W")[0].gtp() == "D4"

    def test_13plus_plays_smaller_losses_than_19plus(self, monkeypatch):
        table = {"Q16": (0.5, 0.52, 0.2, 0.8), "C3": (-8.5, 0.05, 0.3, 0.7), "D4": (-0.5, 0.45, 0.1, 0.9)}
        hp = {"Q16": 0.40, "C3": 0.20, "D4": 0.30}
        table, hp = [{{"Q16": "K10"}.get(k, k): v for k, v in d.items()} for d in (table, hp)]  # 13路の盤に収める
        for cls, want in ((Enigma13PlusStrategy, "D4"), (Enigma19PlusStrategy, "C3")):
            p = cls.KEY_PREFIX + "_opening_deficit_"
            settings = {p + "until_move": 50, p + "stop": 10.0, p + "limit": 10.0}
            s, logs, _q = make(monkeypatch, settings, cls=cls, table=table, hp=hp)
            s.cn.candidate_moves[0]["move"] = "K10"
            assert s._opening_deficit_move("W")[0].gtp() == want, logs

    def test_near_forced_best_move_is_kept_without_probing(self, monkeypatch):
        s, logs, queries = make(monkeypatch, ON, hp={**HP, "Q16": 0.70})
        assert s._opening_deficit_move("W") is None and queries == ["Deficit hp"]
        assert any("near-forced 9d move" in m for m in logs)

    def test_guard_is_logged_and_falls_to_the_next_move(self, monkeypatch):
        s, logs, _q = make(monkeypatch, ON, hp={"Q16": 0.55, "C3": 0.12, "D4": 0.20})
        assert s._opening_deficit_move("W")[0].gtp() == "D4"
        assert any("Deficit: guard dropped [('C3', 0.12)]" in m for m in logs)

    def test_missing_lead_or_human_model_falls_back(self, monkeypatch):
        s, _logs, queries = make(monkeypatch, ON)
        s.cn.analysis = {"root": {}}
        assert s._opening_deficit_move("W") is None and queries == []
        s, _logs, _q = make(monkeypatch, ON)
        s._run_query = lambda *a, **k: None
        assert s._opening_deficit_move("W") is None


class TestGenerateMove:
    """`_generate_move` では 9段委譲より前に判定し、打つ手が無ければ委譲へ落ちる。"""

    def run(self, monkeypatch, settings, **kw):
        s, logs, queries = make(monkeypatch, {P + "opening_humanstyle_moves": 30, **settings}, **kw)

        class Delegate:
            def __init__(self, game, _settings):
                pass

            def generate_move(self):
                return Move.from_gtp("R4", player="W"), "9d"

        monkeypatch.setattr(ai_mod, "HumanStyleStrategy", Delegate)
        return s, s.generate_move()[0].gtp(), logs, queries

    def test_fires_inside_the_handoff_window(self, monkeypatch):
        s, move, logs, _q = self.run(monkeypatch, ON)
        assert move == "C3" and not any("Opening handoff" in m for m in logs)
        assert s.ring_decision["kind"] == "deficit"

    def test_off_and_no_pick_fall_through_to_the_handoff(self, monkeypatch):
        _s, move, _logs, queries = self.run(monkeypatch, {})
        assert move == "R4" and queries == []
        s, move, logs, _q = self.run(monkeypatch, ON, hp={"Q16": 0.60, "C3": 0.10})
        assert move == "R4" and any("Deficit: none" in m for m in logs)
        assert s.ring_decision == {"kind": "best", "trap": False}


# 最善手 Q16 が大きい罠（E 4）・D4 も 9段が打つ大きい罠（損 6）・C3 は損だが罠でない
TRAPS = {"Q16": (20.0, 0.99, 4.0, 0.05), "D4": (14.0, 0.98, 3.0, 0.1), "C3": (19.0, 0.99, 0.3, 0.9)}


class TestSwap:
    """結局最善手を打つ出口でだけ働き、外しや罠を選んだ手番・窓の外・OFF は変わらない。"""

    def run(self, monkeypatch, settings, **kw):
        kw = {"lead": 20.0, "table": TRAPS, **kw}
        s, logs, queries = make(monkeypatch, {P + "opening_humanstyle_moves": 0, **settings}, **kw)
        return s, s.generate_move()[0].gtp(), logs, queries

    def test_swaps_when_no_other_move_is_admissible(self, monkeypatch):
        s, move, logs, queries = self.run(monkeypatch, ON)
        assert move == "D4" and any("Deficit swap: played D4 (lead 20.00 -> 14.00, vloss=6.00," in m for m in logs)
        assert queries == ["Deficit hp", ["Q16", "D4", "C3"]]  # 追加クエリ 0 本
        assert s.ring_decision["phase"] == "deficit swap" and s.ring_decision["trap"] is False

    def test_off_and_outside_the_window_play_the_best_move(self, monkeypatch):
        assert self.run(monkeypatch, {})[1] == "Q16"
        assert self.run(monkeypatch, ON, depth=60)[1] == "Q16"

    def test_entries_do_not_leak_into_the_next_turn(self, monkeypatch):
        s, _move, _logs, _q = self.run(monkeypatch, ON)
        s.cn.depth = 60
        assert s.generate_move()[0].gtp() == "Q16"

    def test_the_best_move_exit_after_scoring(self, monkeypatch):
        """net 比べで最善手が勝った手番でも、出口で罠どうしの差し替えを見る。"""
        cands = [
            {"move": g, "pointsLost": l, "relativePointsLost": l, "visits": 100, "winrate": 0.01}
            for g, l in (("Q16", 0.0), ("C3", 1.0))
        ]
        for settings, want in ((ON, "D4"), ({}, "Q16")):
            s, logs, _q = make(monkeypatch, {P + "opening_humanstyle_moves": 0, **settings}, lead=20.0, table=TRAPS)
            s.cn.candidate_moves = cands
            array = H._hp_array(19, HP)
            probe = s._probe_children
            s._probe_children = lambda gtps, pl, parent_hp=False: (probe(gtps, pl)[0], {"humanPolicy": array})
            assert s.generate_move()[0].gtp() == want, [m for m in logs if "Score" in m or "Pool" in m]
            assert any(m.endswith("best move") for m in logs if "confusion race" in m) is (want == "Q16")
