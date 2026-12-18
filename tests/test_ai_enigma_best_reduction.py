# tests/test_ai_enigma_best_reduction.py
"""難解＋の「最善手を減らす」2 オプション（spec 2026-12-17-enigma-best-reduction-design.md・KataGo/Kivy 不要）。

- 点差の許容 `near_margin`（`enigma9_near_pick`）: 最善手が net 競争に勝った手番で、net の差が margin 以内かつ
  E が最善手以上・find_hp が最善手以下の挑戦者へ替える。ヨセでは働かない
- 接戦の損の重み `close_cost_weight`（`_net_price`）: ヨセ前の net の損失項の重みを min(cost_weight, price) に下げる。
  cost_weight 自体（賭け罠・捨て身の罠の窓の判定）は変えない

どちらも難解＋（`EnigmaPlusMixin`）だけのフックで、既定 OFF・基底の難解はビット同一。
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
    enigma9_near_pick,
)
from katrain.core.constants import AI_OPTION_VALUES

PLUS = [
    (Enigma9PlusStrategy, "enigma9plus"),
    (Enigma13PlusStrategy, "enigma13plus"),
    (Enigma19PlusStrategy, "enigma19plus"),
]
BASES = (Enigma9Strategy, Enigma13Strategy, Enigma19Strategy)


def _plain(values):
    return [v[0] if isinstance(v, tuple) else v for v in values]


def _stub(cls, settings=None):
    katrain_ns = types.SimpleNamespace(log=lambda *a, **k: None)
    game = types.SimpleNamespace(katrain=katrain_ns, current_node=types.SimpleNamespace(next_player="W"))
    return cls(game, settings or {})


def entry(gtp, net, e, find, loss=0.0):
    return {"gtp": gtp, "net": net, "e": e, "find": find, "loss": loss}


class TestNearPick:
    BEST = entry("G7", 2.5, 1.0, 0.10)

    def test_off_returns_none(self):
        scored = [self.BEST, entry("C3", 2.4, 1.2, 0.05)]
        assert enigma9_near_pick(scored, "G7", 0.0) is None
        assert enigma9_near_pick(scored, "G7", None) is None

    def test_picks_a_challenger_that_does_not_make_the_reply_easier(self):
        scored = [self.BEST, entry("C3", 2.1, 1.1, 0.08)]
        assert enigma9_near_pick(scored, "G7", 0.5)["gtp"] == "C3"

    def test_rejects_outside_the_margin(self):
        scored = [self.BEST, entry("C3", 1.9, 1.1, 0.08)]
        assert enigma9_near_pick(scored, "G7", 0.5) is None

    def test_rejects_lower_e(self):
        scored = [self.BEST, entry("C3", 2.4, 0.9, 0.08)]
        assert enigma9_near_pick(scored, "G7", 0.5) is None

    def test_rejects_an_easier_reply(self):
        scored = [self.BEST, entry("C3", 2.4, 1.5, 0.30)]
        assert enigma9_near_pick(scored, "G7", 0.5) is None

    def test_boundaries_are_inclusive(self):
        scored = [self.BEST, entry("C3", 2.0, 1.0, 0.10)]
        assert enigma9_near_pick(scored, "G7", 0.5)["gtp"] == "C3"

    def test_highest_net_wins_and_ties_go_to_the_cheaper_move(self):
        scored = [self.BEST, entry("C3", 2.2, 1.1, 0.08, 0.5), entry("D4", 2.3, 1.1, 0.08, 0.9)]
        assert enigma9_near_pick(scored, "G7", 0.5)["gtp"] == "D4"
        scored = [self.BEST, entry("C3", 2.3, 1.1, 0.08, 0.5), entry("D4", 2.3, 1.1, 0.08, 0.9)]
        assert enigma9_near_pick(scored, "G7", 0.5)["gtp"] == "C3"

    def test_without_best_entry_returns_none(self):
        assert enigma9_near_pick([entry("C3", 2.4, 1.2, 0.05)], "G7", 0.5) is None


class TestHooks:
    def test_base_hooks_are_off(self):
        for cls in BASES:
            s = _stub(cls)
            assert s._net_price() == 1.0 and s._near_margin() == 0.0, cls.__name__

    @pytest.mark.parametrize("cls,prefix", PLUS, ids=[p[1] for p in PLUS])
    def test_plus_defaults_are_off(self, cls, prefix):
        s = _stub(cls)
        assert s._net_price() == 1.0 and s._near_margin() == 0.0

    @pytest.mark.parametrize("cls,prefix", PLUS, ids=[p[1] for p in PLUS])
    def test_plus_reads_its_own_keys(self, cls, prefix):
        s = _stub(cls, {f"{prefix}_near_margin": 0.5, f"{prefix}_close_cost_weight": 0.7})
        assert s._near_margin() == 0.5 and s._net_price() == 0.7

    @pytest.mark.parametrize("cls,prefix", PLUS, ids=[p[1] for p in PLUS])
    def test_off_values_are_gui_options(self, cls, prefix):
        assert 0.0 in _plain(AI_OPTION_VALUES[f"{prefix}_near_margin"])
        assert 1.0 in _plain(AI_OPTION_VALUES[f"{prefix}_close_cost_weight"])


def _hp_array(size, values):
    path = Path(__file__).with_name("test_ai_enigma9.py")
    spec = importlib.util.spec_from_file_location("_enigma9_test_helpers_br", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod._hp_array(size, values)


# 子局面ごとの (lead_after〈打つ側視点〉, wr_after, E, find_hp)。clean["moveInfos"][0]["tag"] で引く
def _install_scores(monkeypatch, table):
    monkeypatch.setattr(ai_mod, "enigma9_verified_metrics", lambda clean, player: table[clean["tag"]][:2])
    monkeypatch.setattr(ai_mod, "enigma9_reply_table", lambda infos, opponent: (infos, "A1"))
    monkeypatch.setattr(ai_mod, "enigma9_expected_punish", lambda replies, hp_of: (table[replies[0]["tag"]][2], 1.0))
    monkeypatch.setattr(ai_mod, "enigma9_reply_findability", lambda replies, hp_of: table[replies[0]["tag"]][3])


def _strategy(cls, settings, *, own_hp, lead=0.5, yose=False, depth=40):
    logs = []
    katrain_ns = types.SimpleNamespace(log=lambda msg, *a, **k: logs.append(str(msg)))
    cands = [
        {"move": "G7", "pointsLost": 0.0, "relativePointsLost": 0.0, "visits": 500, "winrate": 0.5},
        {"move": "C3", "pointsLost": 0.3, "relativePointsLost": 0.3, "visits": 60, "winrate": 0.5},
        {"move": "K10", "pointsLost": 0.3, "relativePointsLost": 0.3, "visits": 60, "winrate": 0.5},
    ]
    node = types.SimpleNamespace(
        next_player="W",
        player="B",
        depth=depth,
        move=None,
        analysis_complete=True,
        analysis={"root": {"scoreLead": -lead}},  # 白番＝黒視点は符号反転
        candidate_moves=cands,
    )
    game = types.SimpleNamespace(katrain=katrain_ns, current_node=node, board_size=(13, 13), board_watch_active=True)
    prefix = cls.KEY_PREFIX
    if yose:
        setattr(game, f"_{prefix}_endgame", True)
    base = {
        f"{prefix}_locality_stddev": 0.0,  # prox = 1.0＝net を手で計算できるように
        f"{prefix}_opening_humanstyle_moves": 0,
        f"{prefix}_gamble_until_move": 0,
        f"{prefix}_underdog_until_move": 0,
        f"{prefix}_min_own_hp": 0.0,
        f"{prefix}_max_loss": 1.5,
        f"{prefix}_target_score": 2.0,
    }
    if cls is Enigma13PlusStrategy:
        base.update({f"{prefix}_min_delta_e": 0.2, f"{prefix}_cheap_loss": 0.3, f"{prefix}_probe_extra": 4})
    base.update(settings)
    s = cls(game, base)
    s._start_ponder = lambda *a, **k: None
    s._run_query = lambda *a, **k: None
    hp = _hp_array(13, own_hp)

    def probe(gtps, player, parent_hp=False):
        probes = {g: {"clean": {"moveInfos": [{"tag": g}], "tag": g}, "hp": {"humanPolicy": hp}} for g in gtps}
        return probes, {"humanPolicy": hp}

    s._probe_children = probe
    return s, logs


# 最善手 G7: E 1.0・find 0.10（受けの見つけにくさ 0.6）・own_hp 0.02（珍しさ 0.92）・損 0 → net 2.52
# C3: 損 0.2・E 1.1・find 0.08（0.68）・own_hp 0.13（0.48）→ net 2.06（差 0.46）。受けは易しくならない
# K10: 損 0.1・E 1.5・find 0.50（0）・own_hp 0.01（0.96）→ net 2.36（差 0.16）だが受けが易しくなる＝対象外
NEAR_TABLE = {"G7": (1.0, 0.55, 1.0, 0.10), "C3": (0.8, 0.52, 1.1, 0.08), "K10": (0.9, 0.53, 1.5, 0.50)}
NEAR_HP = {"G7": 0.02, "C3": 0.13, "K10": 0.01}


class TestNearMarginEndToEnd:
    def test_off_plays_the_best_move(self, monkeypatch):
        _install_scores(monkeypatch, NEAR_TABLE)
        s, logs = _strategy(Enigma13PlusStrategy, {}, own_hp=NEAR_HP)
        move, _ = s.generate_move()
        assert move.gtp() == "G7"
        assert any("Best move wins" in m for m in logs) and not any("Near:" in m for m in logs)

    def test_near_margin_swaps_to_the_move_whose_reply_is_not_easier(self, monkeypatch):
        _install_scores(monkeypatch, NEAR_TABLE)
        s, logs = _strategy(Enigma13PlusStrategy, {"enigma13plus_near_margin": 0.5}, own_hp=NEAR_HP)
        move, reason = s.generate_move()
        assert move.gtp() == "C3"  # K10 は net が高いが受けが易しくなる
        assert any("Near: played C3" in m for m in logs)
        assert s.ring_decision["kind"] == "near" and s.ring_decision["trap"] is False  # ΔE 0.1 < 0.5
        assert "near-tie deviation to C3" in reason

    def test_margin_smaller_than_the_gap_keeps_the_best_move(self, monkeypatch):
        _install_scores(monkeypatch, NEAR_TABLE)
        s, logs = _strategy(Enigma13PlusStrategy, {"enigma13plus_near_margin": 0.3}, own_hp=NEAR_HP)
        move, _ = s.generate_move()
        assert move.gtp() == "G7"

    def test_off_in_yose(self, monkeypatch):
        _install_scores(monkeypatch, NEAR_TABLE)
        s, logs = _strategy(
            Enigma13PlusStrategy, {"enigma13plus_near_margin": 0.5}, own_hp=NEAR_HP, yose=True, lead=12.0
        )
        move, _ = s.generate_move()
        assert move.gtp() == "G7"
        assert not any("Near:" in m for m in logs)

    def test_base_enigma_is_unchanged(self, monkeypatch):
        _install_scores(monkeypatch, NEAR_TABLE)
        s, logs = _strategy(Enigma13Strategy, {}, own_hp=NEAR_HP)
        move, _ = s.generate_move()
        assert move.gtp() == "G7"


# 最善手 G7 は net 2.52（上と同じ）。C3: 損 1.0・E 1.9（ΔE 0.9＝床を通る）・find 0.10（0.6）・own_hp 0.10（0.6）
# → 重み 1.0 で net 2.10（最善手のまま）、重み 0.5 で 2.60（外す）
PRICE_TABLE = {"G7": (1.0, 0.55, 1.0, 0.10), "C3": (0.0, 0.45, 1.9, 0.10), "K10": (0.9, 0.53, 0.2, 0.50)}
PRICE_HP = {"G7": 0.02, "C3": 0.10, "K10": 0.30}


class TestClosePriceEndToEnd:
    def test_off_plays_the_best_move(self, monkeypatch):
        _install_scores(monkeypatch, PRICE_TABLE)
        s, logs = _strategy(Enigma13PlusStrategy, {}, own_hp=PRICE_HP)
        move, _ = s.generate_move()
        assert move.gtp() == "G7"
        assert not any("Close price" in m for m in logs)

    def test_lower_price_buys_the_trap_in_a_close_game(self, monkeypatch):
        _install_scores(monkeypatch, PRICE_TABLE)
        s, logs = _strategy(Enigma13PlusStrategy, {"enigma13plus_close_cost_weight": 0.5}, own_hp=PRICE_HP)
        move, _ = s.generate_move()
        assert move.gtp() == "C3"
        assert any("Close price: cost_weight 1.00 -> 0.50" in m for m in logs)
        assert any("Deviate: played C3" in m for m in logs)

    def test_gamble_window_still_sees_a_close_game(self, monkeypatch):
        # cost_weight 自体は 1.0 のまま＝賭け罠の窓（cost_weight >= 1.0 が条件）は開いたまま
        _install_scores(monkeypatch, PRICE_TABLE)
        s, logs = _strategy(
            Enigma13PlusStrategy,
            {
                "enigma13plus_close_cost_weight": 0.5,
                "enigma13plus_gamble_until_move": 50,
                "enigma13plus_gamble_min_delta_e": 5.0,  # 資格者なし＝通常の比較へ進む
            },
            own_hp=PRICE_HP,
        )
        move, _ = s.generate_move()
        assert any("Gamble: window" in m for m in logs)
        assert move.gtp() == "C3"

    def test_spend_mode_weight_below_the_price_is_kept(self, monkeypatch):
        # lead 10・target 2 → budget 8 > max_loss 1.5 → cost_weight 0.19 < 0.5 ＝ 下げない
        _install_scores(monkeypatch, PRICE_TABLE)
        s, logs = _strategy(Enigma13PlusStrategy, {"enigma13plus_close_cost_weight": 0.5}, own_hp=PRICE_HP, lead=10.0)
        s.generate_move()
        assert any("Spend:" in m for m in logs)
        assert not any("Close price" in m for m in logs)

    def test_off_in_yose(self, monkeypatch):
        _install_scores(monkeypatch, PRICE_TABLE)
        s, logs = _strategy(
            Enigma13PlusStrategy, {"enigma13plus_close_cost_weight": 0.5}, own_hp=PRICE_HP, yose=True, lead=12.0
        )
        s.generate_move()
        assert not any("Close price" in m for m in logs)
