# tests/test_ai_enigma_natural_floor.py
"""難解の「自然さの床」（enigma*_min_own_hp・spec 2026-12-17-enigma-natural-floor-design.md）のテスト（KataGo/Kivy 不要）。

局面は劣勢演出の罠のテストと同じスタブ（13路・黒 +3 目・D4=最善）。親局面の 9段 humanPolicy は
D4 60% / H8 10% / G7 5% / K10 0%（＝K10 は 9段がまず打たない手）。床 OFF では K10 へ外す。
"""

import pytest

from katrain.core.ai import Mimic13Strategy, Veil9Strategy, Veil13Strategy, Veil19Strategy
from katrain.core.constants import AI_OPTION_VALUES
from tests.test_ai_enigma_underdog import ALL_ENIGMA, ON, TRAP, _plain, _underdog_strategy

FLOOR = {"enigma13_min_own_hp": 0.005}


class TestNaturalFloorSettings:
    @pytest.mark.parametrize("cls", ALL_ENIGMA, ids=lambda c: c.KEY_PREFIX)
    def test_default_is_off(self, cls):
        assert cls.SETTING_DEFAULTS["min_own_hp"] == 0.0

    @pytest.mark.parametrize("cls", ALL_ENIGMA, ids=lambda c: c.KEY_PREFIX)
    def test_gui_options(self, cls):
        p = cls.KEY_PREFIX
        assert AI_OPTION_VALUES[f"{p}_min_own_hp"][0] == (0.0, "OFF")
        assert _plain(f"{p}_min_own_hp") == [0.0, 0.002, 0.005, 0.01, 0.02, 0.05]

    @pytest.mark.parametrize("cls", [Mimic13Strategy, Veil9Strategy, Veil13Strategy, Veil19Strategy])
    def test_strategies_with_their_own_pipeline_are_untouched(self, cls):
        assert "min_own_hp" not in cls.SETTING_DEFAULTS


class TestNaturalFloorEndToEnd:
    def test_off_deviates_to_a_move_the_9d_never_plays(self):
        s, logs = _underdog_strategy(Enigma13(), "enigma13")
        assert s.generate_move()[0].gtp() == "K10"
        assert not any("own hp" in m for m in logs)

    def test_zero_is_bit_identical_to_the_missing_key(self):
        a, a_logs = _underdog_strategy(Enigma13(), "enigma13")
        b, b_logs = _underdog_strategy(Enigma13(), "enigma13", {"enigma13_min_own_hp": 0.0})
        assert a.generate_move() == b.generate_move()
        assert a.probed == b.probed
        # 設定の一覧（キーの有無）と経過時間の行だけが違う
        strip = lambda logs: [
            m for m in logs if "着手決定に" not in m and not m.startswith("Initializing")
        ]  # noqa: E731
        assert strip(a_logs) == strip(b_logs)

    def test_floor_drops_the_unnatural_challenger_before_the_probe(self):
        """床で落ちる手の子局面は読まない（spec 2026-12-20-enigma-floor-first-design.md）。残る手の採点は OFF と同じ。"""
        off, off_logs = _underdog_strategy(Enigma13(), "enigma13")
        on, logs = _underdog_strategy(Enigma13(), "enigma13", FLOOR)
        assert on.generate_move()[0].gtp() != "K10"
        assert any("Drop K10: own hp 0.000 < floor 0.005" in m for m in logs)
        off.generate_move()
        assert off.probed == [["D4", "K10", "H8"]]  # OFF は従来どおり親 humanSL と同じ 1 バッチ
        # 先に親 humanSL だけ取り、落とす手を除いた残りを同じ順で読む。空いた枠に別の候補は入れない
        assert on.probed == [[], ["D4", "H8"]]
        score = lambda logs, skip=(): [m for m in logs if "Score " in m and not any(g in m for g in skip)]  # noqa: E731
        assert score(logs) == score(off_logs, skip=("Score K10",))

    def test_everything_floored_probes_only_the_best_move(self):
        s, _ = _underdog_strategy(Enigma13(), "enigma13", {"enigma13_min_own_hp": 0.9})
        assert s.generate_move()[0].gtp() == "D4"
        assert s.probed == [[], ["D4"]]

    def test_humansl_failure_plays_best_without_probing(self):
        s, logs = _underdog_strategy(Enigma13(), "enigma13", FLOOR)
        probe = s._probe_children
        s._probe_children = lambda gtps, pl, parent_hp=False: (probe(gtps, pl)[0], None)
        assert s.generate_move()[0].gtp() == "D4"
        assert s.probed == [[]]
        assert any("HumanSL unavailable" in m for m in logs)

    def test_best_move_is_never_dropped(self):
        # 床が最善手の hp（60%）より上でも最善手は落とさない＝外す先が無くなって最善手を打つ
        s, logs = _underdog_strategy(Enigma13(), "enigma13", {"enigma13_min_own_hp": 0.9})
        assert s.generate_move()[0].gtp() == "D4"
        assert not any("Drop D4" in m for m in logs)
        assert any("Drop H8: own hp" in m for m in logs)

    def test_floor_also_gates_the_underdog_trap(self):
        # G7（hp 5%）は劣勢演出の罠の資格を持つ。床 2% なら打つ、床 10% なら落ちて罠を打たない
        s, _ = _underdog_strategy(Enigma13(), "enigma13", {**ON, "enigma13_min_own_hp": 0.02})
        assert s.generate_move()[0].gtp() == "G7"
        s, logs = _underdog_strategy(Enigma13(), "enigma13", {**ON, "enigma13_min_own_hp": 0.1})
        assert s.generate_move()[0].gtp() != "G7"
        assert any("Drop G7: own hp 0.050 < floor 0.100" in m for m in logs)
        assert not any("Over G7" in m for m in logs)

    def test_floor_also_gates_the_overdraft_trap(self):
        od = {"enigma13_overdraft_deficit": 2.5, "enigma13_overdraft_answered_max": 99.0}
        kw = dict(root_lead=6.0, g7_raw=6.0, g7_lead=0.5, depth=60)
        s, _ = _underdog_strategy(Enigma13(), "enigma13", od, **kw)
        assert s.generate_move()[0].gtp() == "G7"
        s, logs = _underdog_strategy(Enigma13(), "enigma13", {**od, "enigma13_min_own_hp": 0.1}, **kw)
        assert s.generate_move()[0].gtp() != "G7"
        assert any("Drop G7: own hp" in m for m in logs)

    def test_floor_also_gates_the_gamble(self):
        # H8（hp 10%）が賭け罠の資格を持つ局面。床 20% で落ちる
        gamble = {"enigma13_gamble_until_move": 50}
        kw = dict(h8_lead=2.0, h8_wr=0.45, h8=TRAP)
        s, _ = _underdog_strategy(Enigma13(), "enigma13", gamble, **kw)
        assert s.generate_move()[0].gtp() == "H8"
        s, logs = _underdog_strategy(Enigma13(), "enigma13", {**gamble, "enigma13_min_own_hp": 0.2}, **kw)
        assert s.generate_move()[0].gtp() != "H8"
        assert not any("Gamble: played" in m for m in logs)

    def test_over_log_reports_own_hp(self):
        s, logs = _underdog_strategy(Enigma13(), "enigma13", ON)
        s.generate_move()
        assert any("Over G7" in m and "own_hp=0.050" in m for m in logs)

    def test_plus_inherits_the_floor(self):
        s, logs = _underdog_strategy(Enigma13Plus(), "enigma13plus", {"enigma13plus_min_own_hp": 0.005})
        assert s.generate_move()[0].gtp() != "K10"
        assert any("Drop K10: own hp" in m for m in logs)


def Enigma13():
    from katrain.core.ai import Enigma13Strategy

    return Enigma13Strategy


def Enigma13Plus():
    from katrain.core.ai import Enigma13PlusStrategy

    return Enigma13PlusStrategy
