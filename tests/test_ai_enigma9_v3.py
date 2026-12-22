# tests/test_ai_enigma9_v3.py
"""難解＋9路の序盤の劣勢・終局レポート引き下げ（spec 2026-12-22-enigma9-v3-design.md）のテスト（KataGo/Kivy 不要）。

13/19路と共通の選択ロジックは test_ai_enigma_opening_deficit.py / test_ai_enigma_report_lowering.py。ここは 9路だけの違い:
全部 OFF なら従来とビット同一・劣勢でも罠を続けるのは新機能が ON のときだけ・序盤は珍しい手への加点（研究外し）を残す。
"""

import types

import pytest

from katrain.core.ai import (
    ENIGMA9_NATURAL_FORCED_HP,
    ENIGMA_REPORT_OWN_RARE_UNTIL_9,
    Enigma9PlusStrategy,
    Enigma9Strategy,
    Enigma13PlusStrategy,
    Enigma19PlusStrategy,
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
