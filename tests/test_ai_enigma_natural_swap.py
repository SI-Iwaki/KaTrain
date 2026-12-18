# tests/test_ai_enigma_natural_swap.py
"""難解＋の「自然な手への差し替え」（spec 2026-12-17-enigma-best-reduction-design.md §7・KataGo/Kivy 不要）。

最善手を打つ手番のうち失う罠が無い手番だけ、ほぼ損のない自然な手へ替える。序盤の 9段委譲・中盤・ヨセで別々の上限を持ち、
どれも既定 OFF・基底の難解はビット同一。
"""

import importlib.util
from pathlib import Path

import pytest

import katrain.core.ai as ai_mod
from katrain.core.ai import Enigma13PlusStrategy, Enigma13Strategy, enigma9_natural_pick
from katrain.core.constants import AI_OPTION_VALUES
from katrain.core.sgf_parser import Move

_spec = importlib.util.spec_from_file_location(
    "_enigma_best_reduction_helpers", Path(__file__).with_name("test_ai_enigma_best_reduction.py")
)
H = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(H)

P = "enigma13plus_"


def entry(gtp, loss, e, find, own_hp):
    return {"gtp": gtp, "loss": loss, "e": e, "find": find, "own_hp": own_hp}


class TestNaturalPick:
    PLAIN = entry("G7", 0.0, 0.3, 0.60, 0.50)  # 罠でない最善手
    TRAP = entry("G7", 0.0, 1.2, 0.10, 0.02)  # 最善手そのものが良い罠

    def pick(self, scored, loss=0.5, hp=0.05, **kw):
        c = enigma9_natural_pick(scored, "G7", loss, hp, **kw)
        return c and c["gtp"]

    def test_off_and_missing_best(self):
        alt = entry("C3", 0.1, 0.2, 0.7, 0.3)
        assert self.pick([self.PLAIN, alt], loss=0.0) is None
        assert self.pick([self.PLAIN, alt], loss=None) is None
        assert self.pick([alt]) is None

    def test_plain_best_move_is_swapped_even_if_the_reply_gets_easier(self):
        assert self.pick([self.PLAIN, entry("C3", 0.4, 0.2, 0.9, 0.3)]) == "C3"

    def test_best_move_that_is_a_trap_is_kept(self):
        assert self.pick([self.TRAP, entry("C3", 0.1, 0.8, 0.05, 0.3)]) is None  # E が下がる
        assert self.pick([self.TRAP, entry("C3", 0.1, 1.5, 0.40, 0.3)]) is None  # 受けが易しくなる

    def test_trap_is_swapped_only_for_an_equal_or_better_trap(self):
        assert self.pick([self.TRAP, entry("C3", 0.1, 1.2, 0.10, 0.3)]) == "C3"

    def test_loss_and_naturalness_limits_are_inclusive(self):
        assert self.pick([self.PLAIN, entry("C3", 0.5, 0.3, 0.6, 0.05)]) == "C3"
        assert self.pick([self.PLAIN, entry("C3", 0.51, 0.3, 0.6, 0.30)]) is None
        assert self.pick([self.PLAIN, entry("C3", 0.1, 0.3, 0.6, 0.04)]) is None

    def test_mid_ranks_by_e_minus_loss_and_negative_loss_is_not_a_bonus(self):
        scored = [self.PLAIN, entry("C3", 0.0, 0.2, 0.5, 0.40), entry("D4", 0.1, 0.4, 0.5, 0.06)]
        assert self.pick(scored) == "D4"
        scored = [self.PLAIN, entry("C3", -0.4, 0.2, 0.5, 0.40), entry("D4", 0.0, 0.3, 0.5, 0.06)]
        assert self.pick(scored) == "D4"

    def test_opening_takes_the_most_natural_move_and_ignores_e(self):
        scored = [
            {"gtp": "G7", "loss": 0.0, "own_hp": 0.5},
            {"gtp": "C3", "loss": 0.4, "own_hp": 0.20},
            {"gtp": "D4", "loss": 0.0, "own_hp": 0.10},
        ]
        assert self.pick(scored, guard_trap=False) == "C3"


class TestSettings:
    def test_base_is_off(self):
        for cls in H.BASES:
            assert [H._stub(cls)._natural_loss(p) for p in ("opening", "mid", "yose")] == [0.0] * 3

    @pytest.mark.parametrize("cls,prefix", H.PLUS, ids=[p[1] for p in H.PLUS])
    def test_plus_default_off_reads_own_keys_and_matches_the_gui(self, cls, prefix):
        assert [H._stub(cls)._natural_loss(p) for p in ("opening", "mid", "yose")] == [0.0] * 3
        s = H._stub(cls, {f"{prefix}_{p}_natural_loss": v for p, v in (("opening", 0.3), ("mid", 0.5), ("yose", 1.0))})
        assert [s._natural_loss(p) for p in ("opening", "mid", "yose")] == [0.3, 0.5, 1.0]
        for p in ("opening", "mid", "yose"):
            assert 0.0 in H._plain(AI_OPTION_VALUES[f"{prefix}_{p}_natural_loss"])
        assert s._natural_min_hp() in H._plain(AI_OPTION_VALUES[f"{prefix}_natural_min_hp"])


# 最善手 G7 は E 0.3（罠でない）だが受けにくさと珍しさで net 比べに勝つ。C3 は損 0.4・ΔE 0＝ΔE 床で落ちる自然な手
# （床の前のエントリから選ばないと替わらない）。K10 は損 0.2 だが 9段が 1% しか打たない
PLAIN_TABLE = {"G7": (1.0, 0.55, 0.3, 0.10), "C3": (0.6, 0.52, 0.3, 0.50), "K10": (0.8, 0.53, 0.3, 0.50)}
TRAP_TABLE = {**PLAIN_TABLE, "G7": (1.0, 0.55, 1.2, 0.10)}
HP = {"G7": 0.02, "C3": 0.20, "K10": 0.01}


class TestMidAndYose:
    def run(self, monkeypatch, table, settings, cls=Enigma13PlusStrategy, **kw):
        H._install_scores(monkeypatch, table)
        s, logs = H._strategy(cls, settings, own_hp=HP, **kw)
        s.pondered = []
        s._start_ponder = lambda gtp, *a, **k: s.pondered.append(gtp)
        return s, s.generate_move()[0].gtp(), logs

    def test_off_keeps_the_best_move(self, monkeypatch):
        s, move, logs = self.run(monkeypatch, PLAIN_TABLE, {})
        assert move == "G7" and not any("Natural:" in m for m in logs)

    def test_mid_swaps_to_a_move_the_delta_e_floor_dropped(self, monkeypatch):
        s, move, logs = self.run(monkeypatch, PLAIN_TABLE, {P + "mid_natural_loss": 0.5})
        assert move == "C3"
        assert any("DeltaE filter: dropped C3" in m for m in logs)
        assert any("Natural: played C3 (mid" in m for m in logs)
        assert not any("Best move wins" in m for m in logs)  # ログ集計が最善手の手番と数えない
        assert s.ring_decision["kind"] == "natural" and s.ring_decision["trap"] is False
        assert s.pondered == ["C3"]

    def test_mid_keeps_a_best_move_that_is_a_trap(self, monkeypatch):
        s, move, logs = self.run(monkeypatch, TRAP_TABLE, {P + "mid_natural_loss": 0.5})
        assert move == "G7"
        assert any("Natural: none (mid, best E=1.20" in m for m in logs)
        assert any("Best move wins" in m for m in logs)

    def test_mid_respects_the_loss_limit(self, monkeypatch):
        assert self.run(monkeypatch, PLAIN_TABLE, {P + "mid_natural_loss": 0.3})[1] == "G7"

    def test_each_phase_has_its_own_switch(self, monkeypatch):
        yose = dict(yose=True, lead=12.0)
        assert self.run(monkeypatch, PLAIN_TABLE, {P + "mid_natural_loss": 0.5}, **yose)[1] == "G7"
        assert self.run(monkeypatch, PLAIN_TABLE, {P + "yose_natural_loss": 0.5})[1] == "G7"
        s, move, logs = self.run(monkeypatch, PLAIN_TABLE, {P + "yose_natural_loss": 0.5}, **yose)
        assert move == "C3" and any("Natural: played C3 (yose" in m for m in logs)

    def test_base_enigma_ignores_the_keys(self, monkeypatch):
        s, move, logs = self.run(monkeypatch, PLAIN_TABLE, {"enigma13_mid_natural_loss": 0.5}, cls=Enigma13Strategy)
        assert not any("Natural:" in m for m in logs)


class TestOpening:
    TABLE = {"G7": (0.5, 0.50, 0, 0), "C3": (0.2, 0.48, 0, 0), "K10": (0.4, 0.49, 0, 0)}
    OPENING_HP = {"G7": 0.40, "C3": 0.30, "K10": 0.10}

    def run(self, monkeypatch, settings, *, human="G7", table=None, hp=None, cls=Enigma13PlusStrategy):
        H._install_scores(monkeypatch, table or self.TABLE)

        class FakeHuman:
            def __init__(self, game, settings):
                self.player = game.current_node.next_player

            def generate_move(self):
                return Move.from_gtp(human, player=self.player), "human"

        monkeypatch.setattr(ai_mod, "HumanStyleStrategy", FakeHuman)
        prefix = cls.KEY_PREFIX
        hp = hp or self.OPENING_HP
        s, logs = H._strategy(cls, {f"{prefix}_opening_humanstyle_moves": 20, **settings}, own_hp=hp, depth=5)
        s.calls = []
        probe, policy = s._probe_children, H._hp_array(13, hp)
        s._run_query = lambda label, **k: s.calls.append(label) or {"humanPolicy": policy}
        s._probe_children = lambda gtps, *a, **k: s.calls.append(list(gtps)) or probe(gtps, *a, **k)
        return s, s.generate_move()[0].gtp(), logs

    ON = {P + "opening_natural_loss": 0.5}

    def test_off_issues_no_query(self, monkeypatch):
        s, move, logs = self.run(monkeypatch, {})
        assert move == "G7" and s.calls == []

    def test_swaps_to_the_most_natural_verified_move(self, monkeypatch):
        s, move, logs = self.run(monkeypatch, self.ON)
        assert move == "C3"
        assert s.calls == ["Natural opening hp", ["G7", "C3", "K10"]]
        assert any("Natural: played C3 (opening" in m for m in logs)
        assert s.ring_decision["kind"] == "natural" and s.ring_decision["trap"] is False

    def test_human_move_that_is_not_the_best_move_is_left_alone(self, monkeypatch):
        s, move, logs = self.run(monkeypatch, self.ON, human="D4")
        assert move == "D4" and s.calls == []

    def test_no_query_when_nothing_is_within_the_raw_loss(self, monkeypatch):
        s, move, logs = self.run(monkeypatch, {P + "opening_natural_loss": 0.2})  # 生の損は C3・K10 とも 0.3
        assert move == "G7" and s.calls == []

    def test_verified_loss_over_the_limit_is_rejected(self, monkeypatch):
        table = {**self.TABLE, "C3": (-1.5, 0.35, 0, 0)}  # 生の損 0.3 → 検証 2.0
        assert self.run(monkeypatch, self.ON, table=table)[1] == "K10"

    def test_unnatural_moves_are_not_probed(self, monkeypatch):
        s, move, logs = self.run(monkeypatch, self.ON, hp={"G7": 0.5, "C3": 0.09, "K10": 0.02})
        assert move == "G7" and s.calls == ["Natural opening hp"]

    @pytest.mark.parametrize("best_hp,expected", [(0.69, "C3"), (0.71, "G7")])
    def test_near_forced_best_move_is_kept_without_probing(self, monkeypatch, best_hp, expected):
        """9段がほぼ必ず打つ手（受けなど）は、替える先が下限を満たしていても手抜きしない。"""
        s, move, logs = self.run(monkeypatch, self.ON, hp={"G7": best_hp, "C3": 0.20, "K10": 0.10})
        assert move == expected
        if expected == "G7":
            assert s.calls == ["Natural opening hp"]
            assert any("G7 is a near-forced 9d move" in m for m in logs)

    def test_winrate_floor(self, monkeypatch):
        table = {**self.TABLE, "C3": (0.2, 0.20, 0, 0)}
        assert self.run(monkeypatch, self.ON, table=table)[1] == "K10"

    def test_base_enigma_is_unchanged(self, monkeypatch):
        s, move, logs = self.run(monkeypatch, {"enigma13_opening_natural_loss": 0.5}, cls=Enigma13Strategy)
        assert move == "G7" and s.calls == []


class TestWinningSwap:
    """勝勢の差し替え（spec §8）: リードが設定値以上なら、最善手が罠でも自然な手へ替える。"""

    ON = {P + "winning_natural_lead": 10.0}
    run = TestMidAndYose.run

    def test_base_is_off_and_plus_matches_the_gui(self):
        for cls in H.BASES:
            assert H._stub(cls)._winning_natural() == (0.0, 0.0)
        for cls, prefix in H.PLUS:
            assert H._stub(cls)._winning_natural() == (0.0, 2.0)
            assert 0.0 in H._plain(AI_OPTION_VALUES[f"{prefix}_winning_natural_lead"])
            assert 2.0 in H._plain(AI_OPTION_VALUES[f"{prefix}_winning_natural_loss"])

    def test_off_keeps_the_trap(self, monkeypatch):
        s, move, logs = self.run(monkeypatch, TRAP_TABLE, {}, lead=12.0)
        assert move == "G7" and not any("Natural:" in m for m in logs)

    @pytest.mark.parametrize("lead,expected", [(9.9, "G7"), (10.0, "C3"), (30.0, "C3")])
    def test_trap_is_swapped_only_from_the_threshold(self, monkeypatch, lead, expected):
        s, move, logs = self.run(monkeypatch, TRAP_TABLE, self.ON, lead=lead)
        assert move == expected
        assert any("Natural: played C3 (mid winning" in m for m in logs) == (expected == "C3")
        if expected == "C3":
            assert s.ring_decision["kind"] == "natural" and s.ring_decision["trap"] is False
            assert s.pondered == ["C3"]

    def test_loss_limit_and_naturalness_still_apply(self, monkeypatch):
        assert self.run(monkeypatch, TRAP_TABLE, {**self.ON, P + "winning_natural_loss": 0.3}, lead=12.0)[1] == "G7"
        assert self.run(monkeypatch, TRAP_TABLE, {**self.ON, P + "natural_min_hp": 0.21}, lead=12.0)[1] == "G7"

    def test_a_chosen_trap_is_left_alone(self, monkeypatch):
        table = {**TRAP_TABLE, "K10": (0.8, 0.53, 4.0, 0.05)}
        s, move, logs = self.run(monkeypatch, table, self.ON, lead=12.0)
        assert move == "K10" and any("Deviate: played K10" in m for m in logs)

    def test_below_the_threshold_the_mid_swap_keeps_its_own_rule(self, monkeypatch):
        on = {**self.ON, P + "mid_natural_loss": 0.5}
        assert self.run(monkeypatch, TRAP_TABLE, on, lead=5.0)[1] == "G7"
        assert self.run(monkeypatch, PLAIN_TABLE, on, lead=5.0)[1] == "C3"

    def test_yose_with_the_fast_lead_and_with_the_probe(self, monkeypatch):
        s, move, logs = self.run(monkeypatch, TRAP_TABLE, self.ON, yose=True, lead=12.0)
        assert move == "C3" and any("probe skipped" in m for m in logs)
        assert any("Natural: played C3 (yose winning" in m for m in logs)
        for lead, expected in ((12.0, "C3"), (9.0, "G7")):
            H._install_scores(monkeypatch, TRAP_TABLE)
            s, logs = H._strategy(Enigma13PlusStrategy, self.ON, own_hp=HP, yose=True, lead=lead)
            s.game.board_watch_active = False
            s._run_query = lambda *a, _lead=lead, **k: {"rootInfo": {"scoreLead": -_lead}}
            assert s.generate_move()[0].gtp() == expected
            assert any(f"Endgame budget: lead={lead:.2f}" in m for m in logs)

    def test_base_enigma_ignores_the_keys(self, monkeypatch):
        s, move, logs = self.run(
            monkeypatch, TRAP_TABLE, {"enigma13_winning_natural_lead": 10.0}, cls=Enigma13Strategy, lead=12.0
        )
        assert not any("Natural:" in m for m in logs)

    @pytest.mark.parametrize("best_hp,expected", [(0.69, "C3"), (0.71, "G7")])
    @pytest.mark.parametrize(
        "table,settings,lead",
        [(TRAP_TABLE, {P + "winning_natural_lead": 10.0}, 12.0), ({**PLAIN_TABLE, "K10": (-9.0, 0.2, 0.0, 1.0)}, {P + "mid_natural_loss": 0.5}, 0.5)],
        ids=["winning", "mid"],
    )
    def test_near_forced_best_move_is_kept(self, monkeypatch, table, settings, lead, best_hp, expected):
        """9段がほぼ必ず打つ手（受けなど）は、勝勢でも中盤でも手抜きしない（序盤の歯止めと同じ基準）。"""
        H._install_scores(monkeypatch, table)
        s, logs = H._strategy(Enigma13PlusStrategy, settings, own_hp={**HP, "G7": best_hp}, lead=lead)
        assert s.generate_move()[0].gtp() == expected
        assert any("G7 is a near-forced 9d move" in m for m in logs) == (expected == "G7")
