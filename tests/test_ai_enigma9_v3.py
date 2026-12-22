# tests/test_ai_enigma9_v3.py
"""難解＋9路の序盤の劣勢・終局レポート引き下げ（spec 2026-12-22-enigma9-v3-design.md）のテスト（KataGo/Kivy 不要）。

13/19路と共通の選択ロジックは test_ai_enigma_opening_deficit.py / test_ai_enigma_report_lowering.py。ここは 9路だけの違い:
全部 OFF なら従来とビット同一・劣勢でも罠を続けるのは新機能が ON のときだけ・序盤は珍しい手への加点（研究外し）を残す。
"""

import types

import pytest

import katrain.core.ai as ai_module

from katrain.core.ai import (
    ENIGMA9_NATURAL_FORCED_HP,
    ENIGMA_REPORT_BEHIND_MAX_LOSS_9,
    ENIGMA_REPORT_OWN_RARE_UNTIL_9,
    ENIGMA_REPORT_SURPLUS_LOW_RESERVE_9,
    ENIGMA_REPORT_TRAP_KEEP_9,
    ENIGMA_REPORT_TRAP_KEEP_13,
    Enigma9PlusStrategy,
    Enigma9Strategy,
    Enigma13PlusStrategy,
    Enigma19PlusStrategy,
    enigma_report_fallback_pick,
)

P = "enigma9plus_"
ON_SETTINGS = [
    {P + "opening_deficit_until_move": 12},
    {P + "target_accuracy": 50},
    {P + "surplus_trap_max_loss": 6.0},
    {P + "forced_hp_guard": 0.9},
]


def make(settings=None, *, cls=Enigma9PlusStrategy, depth=20, lead=-0.5, winrate=0.35):
    """黒番・黒視点の lead / winrate を持つ局面の戦略（手は選ばせない）。"""
    node = types.SimpleNamespace(
        next_player="B", player="W", depth=depth, move=None, nodes_from_root=None,
        analysis={"root": {"scoreLead": lead, "winrate": winrate}},
        candidate_moves=[{"move": "E5", "pointsLost": 0.0, "visits": 500, "winrate": winrate}],
    )
    game = types.SimpleNamespace(current_node=node, katrain=types.SimpleNamespace(log=lambda *a, **k: None))
    return cls(game, settings or {})


class TestOffIsTheOldBehaviour:
    """既定（全部 OFF）では、`EnigmaDeficitMixin` が上書きしたフックが基底（難解 9路）と同じ値を返す。"""

    def test_every_overridden_hook_matches_the_base(self):
        for depth in (0, 5, 20, 40):
            for lead, wr in ((-3.0, 0.05), (0.0, 0.5), (12.0, 0.99)):
                plus, base = (make(cls=c, depth=depth, lead=lead, winrate=wr) for c in (Enigma9PlusStrategy, Enigma9Strategy))
                for s in (plus, base):
                    s._deficit_entries = []
                    assert s._opening_deficit_move("B") is None
                    assert s._deficit_swap("E5", "B") is None
                    assert s._defer_opening_deficit_for_underdog("B") is False
                    assert s._report_lowering_active() is False
                    assert s._accuracy_state("B") == (False, None)
                    assert s._window_extended("B", lead) is False
                    assert s._traps_when_behind() is False
                    assert s._target_accuracy() == 0 and s._surplus_trap_max_loss() == 0.0
                    assert s._forced_hp_guard() == ENIGMA9_NATURAL_FORCED_HP
                assert plus._winrate_floor("B") == base._winrate_floor("B") > 0
                for args in ((None,), (0.4, 0.5, 0.9), (0.6, 2.5, 0.1), (0.1, 2.5, 0.1)):
                    assert plus._ring_trap(*args) == base._ring_trap(*args)

    @pytest.mark.parametrize("setting", ON_SETTINGS, ids=lambda s: next(iter(s)))
    def test_any_new_feature_keeps_traps_when_behind(self, setting):
        assert make(setting)._traps_when_behind() is True
        assert make(setting, winrate=0.35)._winrate_floor("B") == 0.0
        assert make(setting, winrate=0.65)._winrate_floor("B") == make(winrate=0.65)._winrate_floor("B")


class TestLossesMustPayOff:
    """9路だけの制限（spec §5）: 負けている手番の損の上限と、余剰リードから払わない差し替えの「損 − E」。"""

    ON = {P + "target_accuracy": 50}

    def test_behind_cap_only_when_report_lowering_is_on_and_behind(self):
        assert make(self.ON)._behind_cap(-0.5, 2.0) == ENIGMA_REPORT_BEHIND_MAX_LOSS_9 < 2.0
        assert make(self.ON)._behind_cap(-0.5, 0.4) == 0.4  # 元の上限の方が小さければそのまま
        assert make(self.ON)._behind_cap(0.0, 2.0) == 2.0 and make(self.ON)._behind_cap(None, 2.0) == 2.0
        assert make()._behind_cap(-3.0, 2.0) == 2.0  # 全部 OFF なら従来のまま
        for cls in (Enigma13PlusStrategy, Enigma19PlusStrategy):
            assert make({cls.KEY_PREFIX + "_target_accuracy": 50}, cls=cls)._behind_cap(-3.0, 2.0) == 2.0

    @staticmethod
    def _pick(loss, e, trap_keep, lead=0.5, surplus=0.0, hp=0.3, find=0.2, best_hp=0.3):
        base = {"wr_after": 0.5, "prox": 1.0}
        best = {"gtp": "E5", "loss": 0.0, "e": 0.8, "find": 0.5, "own_hp": best_hp, "lead_after": lead, **base}
        alt = {"gtp": "C3", "loss": loss, "e": e, "find": find, "own_hp": hp, "lead_after": lead - loss, **base}
        got = enigma_report_fallback_pick(
            [best, alt], "E5", lead=lead, target=1.0, cap=2.0, need_acc_drop=True, forced_hp_guard=0.9,
            surplus_max_loss=surplus, surplus_reserve=ENIGMA_REPORT_SURPLUS_LOW_RESERVE_9, trap_keep=trap_keep,
        )
        return got and got["gtp"]

    def test_fallback_refuses_a_loss_the_reply_will_not_pay_back(self):
        assert self._pick(1.2, 0.9, ENIGMA_REPORT_TRAP_KEEP_9) == "C3"
        assert self._pick(1.3, 0.9, ENIGMA_REPORT_TRAP_KEEP_9) is None
        assert self._pick(1.3, 0.9, ENIGMA_REPORT_TRAP_KEEP_13) == "C3"  # 13路は従来のまま

    def test_surplus_lead_may_still_pay_more_than_it_returns(self):
        assert self._pick(1.8, 0.9, ENIGMA_REPORT_TRAP_KEEP_9, lead=9.0, surplus=6.0) == "C3"

    @pytest.mark.parametrize("hp, find, best_hp, played", [
        (0.004, 0.25, 0.3, "C3"),   # 人もたまに打つ珍しさ・受けにくい
        (0.0039, 0.25, 0.3, None),  # 9段がまず打たない
        (0.004, 0.26, 0.3, None),   # 珍しいのに受けやすい
        (0.004, 0.25, 0.8, "C3"),   # 最善手が 9段の 70〜90%
        (0.004, 0.25, 0.9, None),   # 一本道
    ])
    def test_rare_moves_are_allowed_only_when_hard_to_answer(self, hp, find, best_hp, played):
        kw = dict(lead=9.0, surplus=6.0, hp=hp, find=find, best_hp=best_hp)
        assert self._pick(4.0, 2.0, ENIGMA_REPORT_TRAP_KEEP_9, **kw) == played
        assert self._pick(4.0, 2.0, ENIGMA_REPORT_TRAP_KEEP_13, **kw) is None  # 13路は従来のまま

    def test_the_whole_surplus_may_be_spent_in_one_move_but_the_reserve_stays(self):
        assert self._pick(4.0, 2.0, ENIGMA_REPORT_TRAP_KEEP_9, lead=5.0, surplus=6.0) == "C3"
        assert self._pick(4.1, 2.0, ENIGMA_REPORT_TRAP_KEEP_9, lead=5.0, surplus=6.0) is None
        assert self._pick(4.0, 2.0, ENIGMA_REPORT_TRAP_KEEP_13, lead=5.0, surplus=6.0) is None


class TestOpeningNovelty:
    def test_rare_moves_keep_their_bonus_only_in_the_9x9_opening(self):
        on = {P + "target_accuracy": 50}
        assert make(on, depth=0)._report_keeps_own_rare() is True
        assert make(on, depth=ENIGMA_REPORT_OWN_RARE_UNTIL_9 - 1)._report_keeps_own_rare() is True
        assert make(on, depth=ENIGMA_REPORT_OWN_RARE_UNTIL_9)._report_keeps_own_rare() is False
        for cls in (Enigma13PlusStrategy, Enigma19PlusStrategy):
            assert make(cls=cls, depth=0)._report_keeps_own_rare() is False


def test_9x9_limits_are_smaller_than_13x13():
    for name in ("DEFICIT_MAX_LOSS", "DEFICIT_EXTEND_STOP", "DEFICIT_EXTEND_LIMIT", "SURPLUS_RESERVE", "SURPLUS_LOW_RESERVE"):
        assert getattr(Enigma9PlusStrategy, name) < getattr(Enigma13PlusStrategy, name), name


class TestConfirmTheChosenMove:
    """選んだ手だけを深く読み直し、損を小さく見積もっていたら選び直す（レポート引き下げ ON のときだけ）。"""

    @staticmethod
    def clean(lead):
        return {"rootInfo": {"scoreLead": lead, "winrate": 0.5}, "moveInfos": [{"move": "C3", "scoreLead": lead, "visits": 100}]}

    def run(self, monkeypatch, picks, deep, settings=None):
        """picks: 呼ばれるたびに基底が選ぶ手。deep: {手: 読み直したリード or None}。返り値 (選んだ手, 読み直した手, 引き継いだ種)。"""
        s = make({P + "target_accuracy": 50} if settings is None else settings)
        asked, seeds, order = [], [], iter(picks)

        def base(strategy):
            seeds.append(dict(strategy._turn_probe_seed or {}))
            strategy._turn_probe_cache = {g: {"clean": self.clean(2.0), "hp": {}} for g in ("E5", "C4", "G6", "D3")}
            strategy._turn_probe_cache.update(strategy._turn_probe_seed or {})
            gtp = next(order)
            return ai_module.Move.from_gtp(gtp, player="B"), gtp

        def query(label, next_move=None, visits=None, **kwargs):
            assert visits == ai_module.ENIGMA_REPORT_CONFIRM_VISITS_9
            asked.append(next_move.gtp())
            lead = deep[next_move.gtp()]
            return None if lead is None else self.clean(lead)

        monkeypatch.setattr(ai_module.Enigma9Strategy, "_generate_move", base)
        monkeypatch.setattr(s, "_run_query", query)
        move, _why = s._generate_move()
        assert s._turn_probe_seed is None
        return move.gtp(), asked, seeds

    def test_a_move_that_holds_up_is_played(self, monkeypatch):
        assert self.run(monkeypatch, ["C4"], {"C4": 1.5})[:2] == ("C4", ["C4"])

    def test_an_underestimated_loss_is_chosen_again_with_the_deeper_value(self, monkeypatch):
        gtp, asked, seeds = self.run(monkeypatch, ["C4", "G6"], {"C4": -3.0, "G6": 2.0})
        assert (gtp, asked) == ("G6", ["C4", "G6"])
        assert seeds[0] == {} and seeds[1]["C4"]["clean"]["rootInfo"]["scoreLead"] == -3.0

    def test_the_same_move_chosen_again_is_not_read_twice(self, monkeypatch):
        assert self.run(monkeypatch, ["C4", "C4"], {"C4": 1.0})[:2] == ("C4", ["C4"])

    def test_the_best_move_and_a_failed_query_are_kept(self, monkeypatch):
        assert self.run(monkeypatch, ["E5"], {})[:2] == ("E5", [])
        assert self.run(monkeypatch, ["C4"], {"C4": None})[:2] == ("C4", ["C4"])

    def test_it_stops_after_the_limit(self, monkeypatch):
        gtp, asked, _ = self.run(monkeypatch, ["C4", "G6", "D3", "C4"], {"C4": -9.0, "G6": -9.0, "D3": -9.0})
        assert gtp == "C4" and asked == ["C4", "G6", "D3"]

    def test_nothing_is_read_when_the_feature_is_off(self, monkeypatch):
        assert self.run(monkeypatch, ["C4"], {}, settings={})[:2] == ("C4", [])


class TestLastResort:
    """ほかの出口に替え先が無い手番の最後の差し替え: 最善手より失う見込みの目数（費用）が小さい手だけ。"""

    RULE = ai_module.ENIGMA_REPORT_LAST_RESORT_9

    def pick(self, alts, *, lead=1.0, best_e=0.4, best_hp=0.3, **kw):
        best = {"gtp": "E5", "loss": 0.0, "e": best_e, "find": 0.6, "own_hp": best_hp, "lead_after": lead, "wr_after": 0.6}
        entries = [best] + [
            {"gtp": g, "loss": loss, "e": e, "find": find, "own_hp": hp, "lead_after": lead - loss, "wr_after": 0.5}
            for g, loss, e, find, hp in alts
        ]
        got = ai_module.enigma_report_last_resort_pick(entries, "E5", lead=lead, rule=self.RULE, forced_hp_guard=0.9, **kw)
        return got and got["gtp"]

    def test_the_cheapest_move_is_chosen(self):
        assert self.pick([("C3", 1.0, 0.2, 0.3, 0.1), ("D3", 1.2, 0.9, 0.3, 0.1)], lead=2.0) == "D3"  # 費用 1.2 と 0.7

    def test_cost_counts_what_the_best_move_would_have_gained(self):
        assert self.pick([("C3", 1.2, 0.3, 0.3, 0.1)], lead=2.0, best_e=0.4) == "C3"
        assert self.pick([("C3", 1.2, 0.3, 0.3, 0.1)], lead=2.0, best_e=0.8) is None

    @pytest.mark.parametrize("alt", [
        ("C3", 0.2, 0.4, 0.51, 0.1),   # 受けやすい手
        ("C3", 0.2, 0.4, 0.3, 0.009),  # 9段がほぼ打たない手
        ("C3", 0.2, 0.4, 0.2, 0.0039),  # 受けにくくても、人がまず打たない手
        ("C3", 3.1, 4.0, 0.3, 0.1),    # 1 手の損が大きすぎる
        ("C3", 1.1, 1.1, 0.3, 0.1),    # 正しく応じられるとリードがマイナスになる
    ])
    def test_what_is_never_played(self, alt):
        assert self.pick([alt]) is None

    def test_near_forced_best_moves_need_a_harder_reply_and_forced_ones_stay(self):
        assert self.pick([("C3", 0.2, 0.4, 0.3, 0.02)], best_hp=0.8) == "C3"
        assert self.pick([("C3", 0.2, 0.4, 0.4, 0.02)], best_hp=0.8) is None
        assert self.pick([("C3", 0.2, 0.4, 0.3, 0.02)], best_hp=0.9) is None

    def test_a_winning_endgame_keeps_its_margin(self):
        assert self.pick([("C3", 0.5, 0.4, 0.3, 0.1)], lead=1.2) == "C3"
        assert self.pick([("C3", 0.5, 0.4, 0.3, 0.1)], lead=1.2, in_yose=True) is None

    def test_never_used_when_behind(self):
        assert self.pick([("C3", 0.1, 0.4, 0.3, 0.1)], lead=-0.5) is None

    def test_only_9x9_with_report_lowering_uses_it(self):
        assert make({P + "target_accuracy": 50})._last_resort_rule() is self.RULE
        assert make()._last_resort_rule() is None and make(cls=Enigma9Strategy)._last_resort_rule() is None
        for cls in (Enigma13PlusStrategy, Enigma19PlusStrategy):
            assert make({cls.KEY_PREFIX + "_target_accuracy": 50}, cls=cls)._last_resort_rule() is None


class TestEndgameJudgement:
    """ヨセ判定: レポート引き下げ ON の 9路だけ、ほぼ決まった（所有率 90%）点以外を数え、毎手番判定し直す。"""

    def test_only_9x9_with_report_lowering_uses_the_finer_count(self):
        old = (ai_module.PARITY9_UNSETTLED_ABS, True)
        assert make({P + "target_accuracy": 50})._yose_rule() == (ai_module.ENIGMA_REPORT_UNSETTLED_ABS_9, False)
        assert make()._yose_rule() == old and make(cls=Enigma9Strategy)._yose_rule() == old
        for cls in (Enigma13PlusStrategy, Enigma19PlusStrategy):
            assert make({cls.KEY_PREFIX + "_target_accuracy": 50}, cls=cls)._yose_rule() == old

    def test_points_that_could_still_change_hands_delay_the_endgame(self):
        ownership = [0.95] * 60 + [0.7] * 21  # どちらの地か見えてはいるが、21 点はまだ間違えうる
        assert ai_module.parity9_is_endgame(40, ownership, 34, 8) is True
        assert ai_module.parity9_is_endgame(40, ownership, 34, 8, ai_module.ENIGMA_REPORT_UNSETTLED_ABS_9) is False
        assert ai_module.parity9_is_endgame(40, [0.95] * 81, 34, 8, ai_module.ENIGMA_REPORT_UNSETTLED_ABS_9) is True
        assert ai_module.parity9_is_endgame(20, [0.95] * 81, 34, 8, ai_module.ENIGMA_REPORT_UNSETTLED_ABS_9) is False

    @pytest.mark.parametrize("settings, judged_again", [({P + "target_accuracy": 50}, True), ({}, False)])
    def test_the_endgame_is_not_kept_once_judged(self, settings, judged_again):
        """盤が落ち着いてヨセと判定した次の手番に戦いが起きたら、ヨセから戻る（OFF は従来どおり戻らない）。"""
        s = make(settings, depth=40, lead=3.0, winrate=0.8)
        s.cn.children, s.game._enigma9plus_endgame = [], True
        logs = []
        s.game.board_size, s.game.katrain.log = (9, 9), lambda msg, *a: logs.append(msg)
        s._cancel_ponder = s.wait_for_analysis = lambda: None
        s._terminal_band_move = lambda *a: None
        s._run_query = lambda label, **k: {"ownership": [0.0] * 81, "rootInfo": {"scoreLead": 3.0}}

        class Reached(Exception):
            pass

        def stop(*a, **k):
            raise Reached

        s._net_price = stop  # 判定の直後で止める
        with pytest.raises(Reached):
            s._generate_move()
        check = next(m for m in logs if "Endgame check" in m)
        assert check.endswith("not yet" if judged_again else "yose")
