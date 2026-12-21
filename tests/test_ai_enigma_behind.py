# tests/test_ai_enigma_behind.py
"""難解＋13路・19路は劣勢でも罠と外しを続ける（`TRAPS_WHEN_BEHIND`・ユーザーの決定 2026-12-19・KataGo/Kivy 不要）。

従来は勝率が `min_winrate` を割った劣勢（19路の序盤で約 3 目）と、負けているヨセで、外し候補が全部落ちて最善手だけに
なっていた。13路と19路の難解＋だけが変わり（13路は 2026-12-20）、9路と基底の難解は従来どおり。
"""

import importlib.util
import types
from pathlib import Path

import pytest

from katrain.core.ai import (
    STRATEGY_REGISTRY,
    Enigma9PlusStrategy,
    Enigma9Strategy,
    Enigma13PlusStrategy,
    Enigma13Strategy,
    Enigma19PlusStrategy,
    Enigma19Strategy,
)

_spec = importlib.util.spec_from_file_location(
    "_enigma_best_reduction_helpers_bh", Path(__file__).with_name("test_ai_enigma_best_reduction.py")
)
H = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(H)

P = "enigma19plus_"
# 勝率 10% の劣勢。C3 は損 0.5・E 2.5 の良い罠、K10 は損 4.0・E 0.2 の割に合わない手
TABLE = {"G7": (-6.0, 0.10, 0.3, 0.80), "C3": (-6.5, 0.08, 2.5, 0.05), "K10": (-10.0, 0.02, 0.2, 0.90)}


def make(monkeypatch, cls=Enigma19PlusStrategy, *, winrate=0.10, lead=-6.0, yose=False, settings=None, table=TABLE):
    """13路の土台（白番）を 19路の戦略に載せる。winrate / lead は打つ側（白）視点。"""
    H._install_scores(monkeypatch, table)
    prefix = cls.KEY_PREFIX
    hp = {"G7": 0.40, "C3": 0.20, "K10": 0.20}
    values = {f"{prefix}_min_winrate": 0.25, f"{prefix}_max_loss": 5.0, f"{prefix}_endgame_move": 30, **(settings or {})}
    s, logs = H._strategy(cls, values, own_hp=hp, lead=lead, yose=yose)
    s.game.board_size = (cls.BOARD_LEN, cls.BOARD_LEN)
    s.cn.analysis["root"]["winrate"] = 1 - winrate  # root は黒視点
    for c in s.cn.candidate_moves:
        c["winrate"] = winrate
    array = H._hp_array(cls.BOARD_LEN, hp)

    def probe(gtps, player, parent_hp=False):
        return {g: {"clean": {"moveInfos": [{"tag": g}], "tag": g}, "hp": {"humanPolicy": array}} for g in gtps}, {
            "humanPolicy": array
        }

    s._probe_children = probe
    s._run_query = lambda *a, **k: {"rootInfo": {"scoreLead": -lead}, "ownership": [0.9] * cls.BOARD_LEN**2}
    if not yose:
        s.settings[f"{prefix}_endgame_move"] = 300
    return s, logs


def test_only_13plus_and_19plus_change():
    on = {c.__name__ for c in STRATEGY_REGISTRY.values() if getattr(c, "TRAPS_WHEN_BEHIND", False)}
    assert on == {"Enigma13PlusStrategy", "Enigma19PlusStrategy"}


class TestFloor:
    @pytest.mark.parametrize(
        "cls", [Enigma9Strategy, Enigma9PlusStrategy, Enigma13Strategy, Enigma19Strategy]
    )
    def test_others_keep_the_floor(self, cls):
        s = H._stub(cls, {f"{cls.KEY_PREFIX}_min_winrate": 0.3})
        s.cn.analysis = {"root": {"winrate": 0.99}}  # 白の勝率 1%
        assert s._winrate_floor("W") == 0.3

    @pytest.mark.parametrize("player,black_wr,floor", [
        ("W", 0.51, 0.0), ("W", 0.50, 0.25), ("W", 0.10, 0.25), ("B", 0.49, 0.0), ("B", 0.50, 0.25), ("B", None, 0.25),
    ])
    def test_floor_is_off_only_while_behind(self, player, black_wr, floor):
        s = H._stub(Enigma19PlusStrategy, {P + "min_winrate": 0.25})
        s.cn.analysis = {"root": {"winrate": black_wr}}
        assert s._winrate_floor(player) == floor

    def test_missing_analysis_keeps_the_floor(self):
        s = H._stub(Enigma19PlusStrategy, {P + "min_winrate": 0.25})
        s.cn = types.SimpleNamespace(analysis=None)
        assert s._winrate_floor("W") == 0.25


class TestBehind:
    @pytest.mark.parametrize("cls", [Enigma13PlusStrategy, Enigma19PlusStrategy])
    def test_keeps_trapping_when_the_winrate_is_below_the_floor(self, monkeypatch, cls):
        s, logs = make(monkeypatch, cls)
        assert s.generate_move()[0].gtp() == "C3"
        assert any("min_wr=0%" in m for m in logs)

    def test_base_19_still_plays_the_best_move(self, monkeypatch):
        s, _logs = make(monkeypatch, Enigma19Strategy)
        assert s.generate_move()[0].gtp() == "G7"

    def test_a_bad_trade_is_still_refused(self, monkeypatch):
        table = {**TABLE, "C3": (-9.0, 0.03, 0.5, 0.05)}  # 損 3.0 に対して E 0.5
        s, _logs = make(monkeypatch, table=table)
        assert s.generate_move()[0].gtp() == "G7"

    def test_max_loss_still_caps_the_price(self, monkeypatch):
        s, _logs = make(monkeypatch, settings={P + "max_loss": 0.4})
        assert s.generate_move()[0].gtp() == "G7"

    def test_floor_is_back_when_not_behind(self, monkeypatch):
        table = {"G7": (1.0, 0.55, 0.3, 0.80), "C3": (0.5, 0.20, 2.5, 0.05), "K10": (0.0, 0.5, 0.2, 0.90)}
        s, logs = make(monkeypatch, winrate=0.55, lead=1.0, table=table)
        assert s.generate_move()[0].gtp() == "G7"
        assert any("Drop C3: verified wr 20.0% < floor 25%" in m for m in logs)


class TestYose:
    @pytest.mark.parametrize("cls", [Enigma13PlusStrategy, Enigma19PlusStrategy])
    def test_behind_keeps_trapping(self, monkeypatch, cls):
        s, logs = make(monkeypatch, cls, yose=True)
        assert s.generate_move()[0].gtp() == "C3"
        assert any("Endgame budget: lead=-6.00 target=2.0 cap=5.00" in m for m in logs)

    def test_a_narrow_lead_is_still_secured(self, monkeypatch):
        s, _logs = make(monkeypatch, yose=True, winrate=0.7, lead=1.0)
        move, reason = s.generate_move()
        assert move.gtp() == "G7" and "securing result" in reason

    def test_base_19_secures_when_behind(self, monkeypatch):
        s, _logs = make(monkeypatch, Enigma19Strategy, yose=True)
        move, reason = s.generate_move()
        assert move.gtp() == "G7" and "securing result" in reason


# ---- 大劣勢の cap 締め（難解＋第3世代の仕上げ・spec 2026-12-21-enigma-plus-v3-competitive-lowering-design.md §7.2）----
_ON = "forced_hp_guard"  # 束（終局レポート引き下げ）を ON にする最小の組（歯止め 0.95・正確度の目標と余剰の罠は無し）


def _deep_table(lead, k10_loss=4.5):
    """G7 が最善手。K10 は損 k10_loss・E 6.0 の大きい罠（cap 5 なら打つ）、C3 は損 0.2 の割に合わない手。"""
    return {"G7": (lead, 0.10, 0.3, 0.80), "C3": (lead - 0.2, 0.09, 0.3, 0.80), "K10": (lead - k10_loss, 0.02, 6.0, 0.02)}


def _deep(monkeypatch, cls, lead, *, on=True, yose=False, settings=None):
    extra = {f"{cls.KEY_PREFIX}_{_ON}": 0.95} if on else {}
    return make(monkeypatch, cls, lead=lead, yose=yose, table=_deep_table(lead), settings={**extra, **(settings or {})})


class TestDeepBehindCap:
    """束 ON・持碁狙いでない手番で、着手前リードが 13路 −6／19路 −8 以下なら通常の罠探索の cap を 3／4 目に絞る。"""

    @pytest.mark.parametrize("cls, lead, cap", [(Enigma13PlusStrategy, -6.0, 3.0), (Enigma19PlusStrategy, -8.0, 4.0)])
    def test_cap_is_cut_when_deep_behind(self, monkeypatch, cls, lead, cap):
        s, logs = _deep(monkeypatch, cls, lead)
        assert s.generate_move()[0].gtp() != "K10"
        assert any(f"Deep behind: lead {lead:.2f} <= {lead:.1f} -> cap 5.00 -> {cap:.2f}" in m for m in logs)
        assert any(f"Pool: cap={cap:.2f}" in m for m in logs)

    @pytest.mark.parametrize("cls, lead", [(Enigma13PlusStrategy, -5.9), (Enigma19PlusStrategy, -7.9)])
    def test_close_and_slightly_behind_games_keep_the_full_cap(self, monkeypatch, cls, lead):
        s, logs = _deep(monkeypatch, cls, lead)
        assert s.generate_move()[0].gtp() == "K10"
        assert not any("Deep behind" in m for m in logs)

    @pytest.mark.parametrize("cls", [Enigma13PlusStrategy, Enigma19PlusStrategy])
    def test_bundle_off_is_unchanged(self, monkeypatch, cls):
        s, logs = _deep(monkeypatch, cls, -12.0, on=False)
        assert s.generate_move()[0].gtp() == "K10"
        assert not any("Deep behind" in m for m in logs)

    def test_aim_jigo_is_left_alone(self, monkeypatch):
        s, logs = _deep(monkeypatch, Enigma13PlusStrategy, -8.0, settings={"enigma13plus_aim_jigo": True})
        s.generate_move()
        assert not any("Deep behind" in m for m in logs)

    def test_yose_behind_budget_is_cut_too(self, monkeypatch):
        s, logs = _deep(monkeypatch, Enigma13PlusStrategy, -6.0, yose=True)
        assert s.generate_move()[0].gtp() != "K10"
        assert any("Endgame budget: lead=-6.00 target=2.0 cap=5.00" in m for m in logs)
        assert any("Deep behind: lead -6.00 <= -6.0 -> cap 5.00 -> 3.00" in m for m in logs)

    def test_no_cut_when_the_cap_is_already_small(self, monkeypatch):
        s, logs = _deep(monkeypatch, Enigma13PlusStrategy, -8.0, settings={"enigma13plus_max_loss": 2.0})
        s.generate_move()
        assert not any("Deep behind" in m for m in logs) and any("Pool: cap=2.00" in m for m in logs)

    def test_only_13plus_and_19plus_have_it(self):
        on = {c.__name__ for c in STRATEGY_REGISTRY.values() if getattr(c, "DEEP_BEHIND_CAP", None) is not None}
        assert on == {"Enigma13PlusStrategy", "Enigma19PlusStrategy"}
