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


class TestYoseBehindMaxLoss13:
    """13路＋ `yose_behind_max_loss`（既定 0=OFF）: 負けているヨセだけ、外す手の損の上限を絞る。"""

    def cap(self, lead, in_yose=True, cap=6.0, **settings):
        s = Enigma13PlusStrategy.__new__(Enigma13PlusStrategy)
        s.settings = {f"enigma13plus_{k}": v for k, v in settings.items()}
        s._log = lambda *a, **k: None
        return s._behind_cap(lead, cap, in_yose=in_yose)

    def test_off_by_default(self):
        assert Enigma13PlusStrategy.SETTING_DEFAULTS["yose_behind_max_loss"] == 0.0
        assert [self.cap(lead) for lead in (None, 5.0, -2.0, -30.0)] == [6.0] * 4

    def test_applies_only_to_losing_yose(self):
        on = {"yose_behind_max_loss": 0.5}
        assert [self.cap(lead, **on) for lead in (None, 3.0, 0.0, -0.1, -20.0)] == [6.0, 6.0, 6.0, 0.5, 0.5]
        assert self.cap(-20.0, in_yose=False, **on) == 6.0  # ヨセ前には効かない
        assert self.cap(-20.0, cap=0.3, **on) == 0.3  # 上限を広げることはない

    def test_only_13plus_has_it(self):
        assert "yose_behind_max_loss" not in Enigma9PlusStrategy.SETTING_DEFAULTS
        assert "yose_behind_max_loss" not in Enigma19PlusStrategy.SETTING_DEFAULTS

    @pytest.mark.parametrize("limit, played", [(0.0, "C3"), (0.3, "G7")])
    def test_losing_yose_end_to_end(self, monkeypatch, limit, played):
        s, _ = make(monkeypatch, Enigma13PlusStrategy, yose=True, settings={"enigma13plus_yose_behind_max_loss": limit})
        assert s._generate_move()[0].gtp() == played  # C3 は損 0.5 の罠
