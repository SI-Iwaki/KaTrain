# tests/test_ai_enigma_report_lowering.py
"""難解＋13/19路の終局レポート引き下げ（target_accuracy / surplus_trap_max_loss / forced_hp_guard）のテスト（KataGo/Kivy 不要）。"""

import gettext
import os
import types

import pytest

from katrain.core.ai import (
    ENIGMA9_NATURAL_FORCED_HP,
    ENIGMA_REPORT_ABS_TRAP_E,
    ENIGMA_REPORT_SURPLUS_RESERVE,
    ENIGMA_REPORT_SURPLUS_RESERVE_13,
    ENIGMA_REPORT_TERMINAL_MIN_VISITS,
    Enigma9PlusStrategy,
    Enigma13PlusStrategy,
    Enigma19PlusStrategy,
    Enigma19Strategy,
    enigma9_delta_e_filter,
    enigma_deficit_pick,
    enigma_inject_human_candidates,
    enigma_live_report,
    enigma_report_fallback_pick,
    enigma_terminal_swap,
    game_report,
)
from katrain.core.constants import AI_OPTION_ORDER, AI_OPTION_VALUES
from katrain.core.game import GameNode
from katrain.core.sgf_parser import Move
from katrain.core.utils import find_package_resource
from katrain.gui import ai_help

KEYS_13 = (
    "enigma13plus_target_accuracy",
    "enigma13plus_surplus_trap_max_loss",
    "enigma13plus_forced_hp_guard",
)
KEYS_19 = (
    "enigma19plus_target_accuracy",
    "enigma19plus_surplus_trap_max_loss",
    "enigma19plus_forced_hp_guard",
)
SIZE = (19, 19)


def _hp_vec(mapping, size=SIZE):
    bx, by = size
    vec = [0.0] * (bx * by + 1)
    for gtp, val in mapping.items():
        if gtp == "pass":
            vec[-1] = val
        else:
            x, y = Move.from_gtp(gtp).coords
            vec[(by - 1 - y) * bx + x] = val
    return vec


def _entry(gtp, loss, e, find, own_hp, lead_after=20.0, wr_after=0.95, prox=1.0):
    return {
        "gtp": gtp, "loss": loss, "e": e, "find": find, "own_hp": own_hp,
        "lead_after": lead_after, "wr_after": wr_after, "prox": prox,
    }


def _clean_probe(lead_b, winrate_b, replies_w, size=SIZE):
    """白番視点の replies_w = [(gtp, scoreLead_b, visits), ...]"""
    return {
        "rootInfo": {"scoreLead": lead_b, "winrate": winrate_b},
        "moveInfos": [
            {"move": gtp, "scoreLead": lead, "visits": vis}
            for gtp, lead, vis in replies_w
        ],
    }


def _build_analyzed_tree():
    """実局に近い解析付き棋譜ノード列を作り、game_report と enigma_live_report の一致を検証する。"""
    root = GameNode(properties={"SZ": 19, "RU": "japanese", "KM": 6.5})
    node = root
    seq = [
        ("B", "D4", 0.5, 0.52, [
            {"move": "D4", "order": 0, "prior": 0.6, "pointsLost": 0.0, "scoreLead": 0.5, "visits": 400},
            {"move": "Q16", "order": 1, "prior": 0.3, "pointsLost": 0.4, "scoreLead": 0.1, "visits": 200},
            {"move": "C3", "order": 2, "prior": 0.1, "pointsLost": 1.2, "scoreLead": -0.7, "visits": 50},
        ]),
        ("W", "Q16", 0.5, 0.52, [
            {"move": "Q16", "order": 0, "prior": 0.7, "pointsLost": 0.0, "scoreLead": 0.5, "visits": 400},
            {"move": "D16", "order": 1, "prior": 0.3, "pointsLost": 0.8, "scoreLead": 1.3, "visits": 100},
        ]),
        ("B", "C3", 1.3, 0.55, [
            {"move": "D16", "order": 0, "prior": 0.5, "pointsLost": 0.0, "scoreLead": 1.3, "visits": 400},
            {"move": "C3", "order": 1, "prior": 0.3, "pointsLost": 4.2, "scoreLead": -2.9, "visits": 100},
            {"move": "R14", "order": 2, "prior": 0.2, "pointsLost": 6.0, "scoreLead": -4.7, "visits": 20},
        ]),
        ("W", "R14", -2.9, 0.35, [
            {"move": "D16", "order": 0, "prior": 0.8, "pointsLost": 0.0, "scoreLead": -2.9, "visits": 400},
            {"move": "R14", "order": 1, "prior": 0.2, "pointsLost": 2.5, "scoreLead": -0.4, "visits": 100},
        ]),
        ("B", "D16", -0.4, 0.48, [
            {"move": "D16", "order": 0, "prior": 0.9, "pointsLost": 0.0, "scoreLead": -0.4, "visits": 400},
            {"move": "K10", "order": 1, "prior": 0.1, "pointsLost": 1.5, "scoreLead": -1.9, "visits": 50},
        ]),
    ]
    for player, played, root_lead, root_wr, infos in seq:
        node.analysis["root"] = {"scoreLead": root_lead, "winrate": root_wr}
        node.analysis["moves"] = {
            m["move"]: {**m, "winrate": root_wr} for m in infos
        }
        node.analysis["completed"] = True
        nxt = node.play(Move.from_gtp(played, player=player))
        node = nxt
    node.analysis["root"] = {"scoreLead": -0.4, "winrate": 0.48}
    node.analysis["completed"] = True
    return node


class TestReportLoweringSettings:
    def test_only_13plus_and_19plus_have_the_keys_and_defaults_are_off(self):
        for cls, keys, want_reserve in (
            (Enigma13PlusStrategy, KEYS_13, ENIGMA_REPORT_SURPLUS_RESERVE_13),
            (Enigma19PlusStrategy, KEYS_19, ENIGMA_REPORT_SURPLUS_RESERVE),
        ):
            assert cls.SETTING_DEFAULTS["target_accuracy"] == 0
            assert cls.SETTING_DEFAULTS["surplus_trap_max_loss"] == 0.0
            assert cls.SETTING_DEFAULTS["forced_hp_guard"] == ENIGMA9_NATURAL_FORCED_HP
            assert cls.SURPLUS_RESERVE == want_reserve
            for k in keys:
                assert k in AI_OPTION_VALUES
                assert k in AI_OPTION_ORDER
            p = cls.KEY_PREFIX
            assert AI_OPTION_VALUES[f"{p}_target_accuracy"][0] == (0, "OFF")
            assert AI_OPTION_VALUES[f"{p}_surplus_trap_max_loss"][0] == (0.0, "OFF")
            assert AI_OPTION_VALUES[f"{p}_forced_hp_guard"][0] == (0.7, "70%")
        assert Enigma13PlusStrategy.SURPLUS_RESERVE == 6.0
        assert Enigma19PlusStrategy.SURPLUS_RESERVE == 10.0
        for cls in (Enigma9PlusStrategy, Enigma19Strategy):
            for suffix in ("target_accuracy", "surplus_trap_max_loss", "forced_hp_guard"):
                assert suffix not in cls.SETTING_DEFAULTS
            game = types.SimpleNamespace(current_node=None, katrain=types.SimpleNamespace(log=lambda *a, **k: None))
            assert cls(game, {})._report_lowering_active() is False

    def test_active_flag_turns_on_only_when_non_default(self):
        game = types.SimpleNamespace(current_node=None, katrain=types.SimpleNamespace(log=lambda *a, **k: None))
        for cls in (Enigma13PlusStrategy, Enigma19PlusStrategy):
            p = cls.KEY_PREFIX
            assert cls(game, {})._report_lowering_active() is False
            assert cls(game, {f"{p}_target_accuracy": 50})._report_lowering_active() is True
            assert cls(game, {f"{p}_surplus_trap_max_loss": 8.0})._report_lowering_active() is True
            assert cls(game, {f"{p}_forced_hp_guard": 0.9})._report_lowering_active() is True

    def test_13plus_uses_6_point_surplus_reserve(self):
        best_ok = _entry("BEST", 0.0, 3.0, 0.10, 0.30, lead_after=10.5)
        trap_ok = _entry("TRAP", 4.0, 3.0, 0.10, 0.25, lead_after=6.5)
        # lead=10.5 -> surplus=4.5 -> reserve 6.0 なら残り 6.5 >= 6.0 で許可
        # ただし rate 0.35 では 4.5*0.35=1.575 なので max(2.0, ...)=2.0 になる点に注意:
        # 4.0 通すには surplus >= 11.4 (lead >= 17.4)。まず lead=17.5 で 6.0 reserve を検証し、
        # lead=9.0（残り 5.0 < 6.0）で弾かれることも確認する。
        best_big = _entry("BEST", 0.0, 3.0, 0.10, 0.30, lead_after=18.0)
        trap_big = _entry("TRAP", 4.0, 3.0, 0.10, 0.25, lead_after=14.0)
        # 19路 reserve=10.0 では surplus=8.0 -> cap=max(2.0, 2.8)=2.8 < 4.0 で不採用
        assert enigma_report_fallback_pick(
            [best_big, trap_big], "BEST",
            lead=18.0, surplus_max_loss=8.0, forced_hp_guard=0.9, need_acc_drop=True,
            surplus_reserve=ENIGMA_REPORT_SURPLUS_RESERVE,
        ) is None
        # 13路 reserve=6.0 では surplus=12.0 -> cap=max(2.0, 4.2)=4.2 >= 4.0 で採用
        pick_13 = enigma_report_fallback_pick(
            [best_big, trap_big], "BEST",
            lead=18.0, surplus_max_loss=8.0, forced_hp_guard=0.9, need_acc_drop=True,
            surplus_reserve=ENIGMA_REPORT_SURPLUS_RESERVE_13,
        )
        assert pick_13 is not None and pick_13["gtp"] == "TRAP"
        # 残りリードが 6.0 未満（5.0）になる候補は 13路 reserve=6.0 でも不採用
        best_low = _entry("BEST", 0.0, 3.0, 0.10, 0.30, lead_after=9.0)
        trap_low = _entry("TRAP", 4.0, 3.0, 0.10, 0.25, lead_after=5.0)
        assert enigma_report_fallback_pick(
            [best_low, trap_low], "BEST",
            lead=9.0, surplus_max_loss=8.0, forced_hp_guard=0.9, need_acc_drop=True,
            surplus_reserve=ENIGMA_REPORT_SURPLUS_RESERVE_13,
        ) is None
        assert best_ok and trap_ok

    def test_jp_help_includes_lowering_tips_for_13plus_and_19plus(self):
        locale_dir = os.path.join(os.path.dirname(find_package_resource("katrain/i18n/__init__.py")), "locales")
        t = gettext.translation("katrain", locale_dir, languages=["jp"]).gettext
        for strategy, keys in (("ai:enigma13plus", KEYS_13), ("ai:enigma19plus", KEYS_19)):
            rendered = ai_help.compose_ai_help(strategy, list(keys), t).replace("\u00a0", " ")
            assert "【終局レポート（最善手一致率・正確度）を下げる推奨設定】" in rendered
            assert "さらに一致率・正確度を下げたい場合" in rendered
            assert "10 visits 以上" in rendered


class TestLiveReport:
    def test_matches_game_report_exactly(self):
        node = _build_analyzed_tree()
        fake_game = types.SimpleNamespace(current_node=node, board_size=SIZE)
        stats, _, _ = game_report(fake_game, [12, 6, 3, 1.5, 0.5, 0])
        for bw in "BW":
            live = enigma_live_report(node.nodes_from_root, bw)
            assert live is not None
            assert live["accuracy"] == pytest.approx(stats[bw]["accuracy"])
            assert live["wt_loss"] == pytest.approx(stats[bw]["weighted_ptloss"])
            assert live["mean_loss"] == pytest.approx(stats[bw]["mean_ptloss"])
            assert live["top1_rate"] == pytest.approx(stats[bw]["ai_top_move"])

    def test_returns_none_when_no_analyzed_moves(self):
        root = GameNode(properties={"SZ": 19, "RU": "japanese", "KM": 6.5})
        assert enigma_live_report(root.nodes_from_root, "B") is None


class TestPillar1InjectAndPrefilter:
    def test_inject_selects_top_k_above_min_hp_excluding_existing_and_best(self):
        hp = {"D4": 0.40, "Q16": 0.25, "C3": 0.15, "R14": 0.10, "D16": 0.08, "K10": 0.06, "A1": 0.04, "pass": 0.9}
        hp_of = lambda g: hp.get(g, 0.0)
        inj = enigma_inject_human_candidates({"Q16"}, "D4", hp_of, SIZE, min_hp=0.05, top_k=3)
        assert [c["gtp"] for c in inj] == ["C3", "R14", "D16"]
        assert all(c["visits"] == 0 and c["injected"] is True for c in inj)

    def test_inject_respects_board_occupancy(self):
        hp = {"C3": 0.20, "D16": 0.10}
        board = [[None for _ in range(19)] for _ in range(19)]
        cx, cy = Move.from_gtp("C3").coords
        board[cy][cx] = "B"
        inj = enigma_inject_human_candidates(set(), "D4", lambda g: hp.get(g, 0.0), SIZE, board=board, min_hp=0.05)
        assert [c["gtp"] for c in inj] == ["D16"]

    def test_prefilter_and_cache_reuse_within_turn_and_no_cross_turn_leak(self):
        root = GameNode(properties={"SZ": 19, "RU": "japanese", "KM": 6.5})
        node = root.play(Move.from_gtp("D4", player="W"))
        node.analysis["root"] = {"scoreLead": 3.0, "winrate": 0.65}
        node.analysis["moves"] = {
            "Q16": {"move": "Q16", "order": 0, "prior": 0.5, "pointsLost": 0.0, "scoreLead": 3.0, "winrate": 0.65, "visits": 300},
            "A1": {"move": "A1", "order": 1, "prior": 0.1, "pointsLost": 0.5, "scoreLead": 2.5, "winrate": 0.60, "visits": 50},
            "C3": {"move": "C3", "order": 2, "prior": 0.2, "pointsLost": 1.0, "scoreLead": 2.0, "winrate": 0.58, "visits": 50},
            "D16": {"move": "D16", "order": 3, "prior": 0.1, "pointsLost": 2.0, "scoreLead": 1.0, "winrate": 0.52, "visits": 50},
        }
        node.analysis["completed"] = True
        parent_hp = _hp_vec({"Q16": 0.40, "A1": 0.001, "C3": 0.25, "D16": 0.20, "K10": 0.10})
        child_hp = _hp_vec({"R14": 0.05, "R15": 0.95})
        probe_calls = []

        def fake_probe(gtps, player, parent_hp=False):
            probe_calls.append(list(gtps))
            res = {}
            for g in gtps:
                if g == "Q16":
                    res[g] = {"clean": _clean_probe(3.0, 0.65, [("R14", 3.0, 100), ("R15", 3.0, 50)]), "hp": {"humanPolicy": child_hp}}
                elif g == "C3":
                    res[g] = {"clean": _clean_probe(2.0, 0.58, [("R14", 2.0, 100), ("R15", 6.0, 50)]), "hp": {"humanPolicy": child_hp}}
                else:
                    res[g] = {"clean": _clean_probe(1.5, 0.55, [("R14", 1.5, 100), ("R15", 4.5, 50)]), "hp": {"humanPolicy": child_hp}}
            return res, ({"humanPolicy": parent_hp_vec} if parent_hp else None)

        parent_hp_vec = parent_hp
        game = types.SimpleNamespace(
            current_node=node, board_size=SIZE, board_watch_probe_warm=False,
            katrain=types.SimpleNamespace(log=lambda *a, **k: None),
        )
        strat = Enigma19PlusStrategy(game, {
            "enigma19plus_min_own_hp": 0.01,
            "enigma19plus_target_accuracy": 50,
            "enigma19plus_surplus_trap_max_loss": 12.0,
            "enigma19plus_forced_hp_guard": 0.9,
            "enigma19plus_opening_humanstyle_moves": 0,
            "enigma19plus_opening_deficit_until_move": 0,
            "enigma19plus_underdog_until_move": 0,
            "enigma19plus_endgame_move": 180,
            "enigma19plus_max_loss": 10.0,
            "enigma19plus_min_winrate": 0.25,
        })
        strat._cancel_ponder = lambda: None
        strat._start_ponder = lambda *a, **k: None
        strat.wait_for_analysis = lambda: None
        strat._probe_children = fake_probe

        mv, _ = strat.generate_move()
        assert mv.gtp() != "A1"
        # A1 (hp 0.001 < 0.01) は shortlist 前に落とされ一度もプローブされない。K10 (0 visit, hp 0.10) は注入される
        probed_flat = [g for call in probe_calls for g in call]
        assert "A1" not in probed_flat
        assert "K10" in probed_flat
        # _turn_probe_cache が次手番開始でリセットされる
        probe_calls.clear()
        strat._turn_probe_cache["C3"] = {"stale": True}
        strat.generate_move()
        probed_flat2 = [g for call in probe_calls for g in call]
        assert "C3" in probed_flat2


class TestPillar2DeltaEAndFallback:
    def test_delta_e_filter_abs_trap_exemption(self):
        scored = [
            {"gtp": "BEST", "e": 5.0, "find": 0.05, "loss": 0.0},
            {"gtp": "TRAP", "e": 2.5, "find": 0.20, "loss": 4.0},
            {"gtp": "EASY", "e": 2.5, "find": 0.50, "loss": 4.0},
            {"gtp": "WEAK", "e": 1.5, "find": 0.10, "loss": 4.0},
        ]
        kept_off, _ = enigma9_delta_e_filter(scored, "BEST", 0.2, 0.3)
        assert [c["gtp"] for c in kept_off] == ["BEST"]
        kept_on, _ = enigma9_delta_e_filter(scored, "BEST", 0.2, 0.3, abs_trap_e=ENIGMA_REPORT_ABS_TRAP_E)
        assert [c["gtp"] for c in kept_on] == ["BEST", "TRAP"]

    def test_fallback_prefers_heavy_trap_when_need_acc_drop_and_respects_reserve(self):
        best = _entry("BEST", 0.0, 4.3, 0.10, 0.35, lead_after=26.0)
        small = _entry("SMALL", 1.2, 4.4, 0.10, 0.30, lead_after=24.8)
        heavy = _entry("HEAVY", 5.5, 4.2, 0.10, 0.30, lead_after=20.5)
        too_deep = _entry("DEEP", 13.0, 6.0, 0.05, 0.30, lead_after=9.0)  # lead < 10.0
        pick = enigma_report_fallback_pick(
            [best, small, heavy, too_deep], "BEST",
            lead=26.0, target=2.0, in_yose=False, min_wr=0.25,
            surplus_max_loss=12.0, forced_hp_guard=0.9, need_acc_drop=True,
        )
        assert pick is not None and pick["gtp"] == "HEAVY"

        # 目標到達済み（need_acc_drop=False）なら重い損より軽い罠を選ぶ
        pick_met = enigma_report_fallback_pick(
            [best, small, heavy], "BEST",
            lead=26.0, target=2.0, in_yose=False, min_wr=0.25,
            surplus_max_loss=12.0, forced_hp_guard=0.9, need_acc_drop=False,
        )
        assert pick_met is not None and pick_met["gtp"] == "SMALL"

    def test_fallback_works_in_yose_with_reserve(self):
        best = _entry("BEST", 0.0, 4.0, 0.08, 0.30, lead_after=25.0)
        yose_trap = _entry("YOSE", 4.0, 3.8, 0.12, 0.25, lead_after=21.0)
        pick = enigma_report_fallback_pick(
            [best, yose_trap], "BEST",
            lead=25.0, target=2.0, in_yose=True, min_wr=0.25,
            surplus_max_loss=12.0, forced_hp_guard=0.9, need_acc_drop=True,
        )
        assert pick is not None and pick["gtp"] == "YOSE"

    def test_fallback_runs_before_winning_natural(self):
        """winning_natural (2.0 目 cap) に奪われず、report fallback が 5.5 目罠を選ぶこと。"""
        root = GameNode(properties={"SZ": 19, "RU": "japanese", "KM": 6.5})
        node = root.play(Move.from_gtp("D4", player="W"))
        node.analysis["root"] = {"scoreLead": 28.0, "winrate": 0.99}
        node.analysis["moves"] = {
            "Q16": {"move": "Q16", "order": 0, "prior": 0.5, "pointsLost": 0.0, "scoreLead": 28.0, "winrate": 0.99, "visits": 400},
            "C3": {"move": "C3", "order": 1, "prior": 0.25, "pointsLost": 1.2, "scoreLead": 26.8, "winrate": 0.98, "visits": 100},
            "D16": {"move": "D16", "order": 2, "prior": 0.25, "pointsLost": 5.5, "scoreLead": 22.5, "winrate": 0.95, "visits": 100},
        }
        node.analysis["completed"] = True
        parent_hp_vec = _hp_vec({"Q16": 0.35, "C3": 0.30, "D16": 0.25})
        child_hp = _hp_vec({"R14": 0.10, "R15": 0.90})

        def fake_probe(gtps, player, parent_hp=False):
            res = {}
            for g in gtps:
                if g == "Q16":
                    res[g] = {"clean": _clean_probe(28.0, 0.99, [("R14", 28.0, 100), ("R15", 32.5, 50)]), "hp": {"humanPolicy": child_hp}}
                elif g == "C3":
                    res[g] = {"clean": _clean_probe(26.8, 0.98, [("R14", 26.8, 100), ("R15", 31.3, 50)]), "hp": {"humanPolicy": child_hp}}
                else:
                    res[g] = {"clean": _clean_probe(22.5, 0.95, [("R14", 22.5, 100), ("R15", 27.0, 50)]), "hp": {"humanPolicy": child_hp}}
            return res, ({"humanPolicy": parent_hp_vec} if parent_hp else None)

        game = types.SimpleNamespace(
            current_node=node, board_size=SIZE, board_watch_probe_warm=False,
            katrain=types.SimpleNamespace(log=lambda *a, **k: None),
        )
        strat = Enigma19PlusStrategy(game, {
            "enigma19plus_target_accuracy": 50,
            "enigma19plus_surplus_trap_max_loss": 12.0,
            "enigma19plus_forced_hp_guard": 0.9,
            "enigma19plus_winning_natural_lead": 10.0,
            "enigma19plus_winning_natural_loss": 2.0,
            "enigma19plus_opening_humanstyle_moves": 0,
            "enigma19plus_opening_deficit_until_move": 0,
            "enigma19plus_underdog_until_move": 0,
            "enigma19plus_endgame_move": 180,
            "enigma19plus_max_loss": 10.0,
            "enigma19plus_large_lead_max_loss": 14.0,
            "enigma19plus_min_winrate": 0.25,
            "enigma19plus_net_margin": 10.0,  # 強制的に chosen is None にする
        })
        strat._cancel_ponder = lambda: None
        strat._start_ponder = lambda *a, **k: None
        strat.wait_for_analysis = lambda: None
        strat._probe_children = fake_probe

        mv, _ = strat.generate_move()
        assert mv.gtp() == "D16"

    def test_non_surplus_rules_respect_cap_and_aim_jigo(self):
        # (1) 非余剰の橋渡し手（loss=2.0）は cap=1.0 で弾かれ、cap=None / cap=2.5 では通る
        best = _entry("BEST", 0.0, 1.4, 0.15, 0.30, lead_after=4.0)
        bridge = _entry("BRIDGE", 2.0, 1.2, 0.20, 0.20, lead_after=2.0)
        assert enigma_report_fallback_pick(
            [best, bridge], "BEST", lead=4.0, surplus_max_loss=0.0, forced_hp_guard=0.9, cap=1.0,
        ) is None
        pick_unbounded = enigma_report_fallback_pick(
            [best, bridge], "BEST", lead=4.0, surplus_max_loss=0.0, forced_hp_guard=0.9, cap=None,
        )
        assert pick_unbounded is not None and pick_unbounded["gtp"] == "BRIDGE"
        pick_ok = enigma_report_fallback_pick(
            [best, bridge], "BEST", lead=4.0, surplus_max_loss=0.0, forced_hp_guard=0.9, cap=2.5,
        )
        assert pick_ok is not None and pick_ok["gtp"] == "BRIDGE"

        # (2) aim_jigo=True では余剰罠でも cap=3.0 を超えない
        best_lead = _entry("BEST", 0.0, 4.3, 0.10, 0.35, lead_after=26.0)
        heavy = _entry("HEAVY", 5.5, 4.2, 0.10, 0.30, lead_after=20.5)
        small = _entry("SMALL", 2.5, 4.2, 0.10, 0.30, lead_after=23.5)
        assert enigma_report_fallback_pick(
            [best_lead, heavy], "BEST",
            lead=26.0, surplus_max_loss=12.0, forced_hp_guard=0.9, need_acc_drop=True,
            cap=3.0, aim_jigo=True,
        ) is None
        pick_jigo = enigma_report_fallback_pick(
            [best_lead, heavy, small], "BEST",
            lead=26.0, surplus_max_loss=12.0, forced_hp_guard=0.9, need_acc_drop=True,
            cap=3.0, aim_jigo=True,
        )
        assert pick_jigo is not None and pick_jigo["gtp"] == "SMALL"


class TestPillar3ForcedHpGuard:
    def test_guard_blocks_above_forced_hp_and_filters_semi_forced_band(self):
        best_92 = _entry("BEST", 0.0, 2.5, 0.08, 0.92, lead_after=22.0)
        alt_ok = _entry("OK", 2.0, 2.4, 0.20, 0.12, lead_after=20.0)
        assert enigma_report_fallback_pick(
            [best_92, alt_ok], "BEST", lead=22.0, surplus_max_loss=12.0, forced_hp_guard=0.9,
        ) is None

        best_80 = _entry("BEST", 0.0, 2.5, 0.08, 0.80, lead_after=22.0)
        alt_easy = _entry("EASY", 2.0, 2.4, 0.45, 0.20, lead_after=20.0)
        alt_low_e = _entry("LOWE", 2.0, 1.0, 0.15, 0.20, lead_after=20.0)
        alt_rare = _entry("RARE", 2.0, 2.4, 0.15, 0.04, lead_after=20.0, prox=0.8)
        assert enigma_report_fallback_pick(
            [best_80, alt_easy, alt_low_e, alt_rare], "BEST",
            lead=22.0, surplus_max_loss=12.0, forced_hp_guard=0.9,
        ) is None

        alt_local = _entry("LOCAL", 2.0, 2.4, 0.20, 0.07, lead_after=20.0, prox=0.6)
        pick = enigma_report_fallback_pick(
            [best_80, alt_easy, alt_local], "BEST",
            lead=22.0, surplus_max_loss=12.0, forced_hp_guard=0.9,
        )
        assert pick is not None and pick["gtp"] == "LOCAL"

    def test_deficit_pick_semi_forced_filter(self):
        best = {"gtp": "Q16", "loss": 0.0, "lead": 10.0, "own_hp": 0.80, "e": 1.6, "find": 0.10}
        easy = {"gtp": "C3", "loss": 4.0, "lead": 6.0, "own_hp": 0.20, "e": 1.5, "find": 0.50}
        hard = {"gtp": "D16", "loss": 3.0, "lead": 7.0, "own_hp": 0.20, "e": 1.4, "find": 0.25}
        pick, _ = enigma_deficit_pick([best, easy, hard], "Q16", 25.0, semi_forced=True)
        assert pick is not None and pick["gtp"] == "D16"


class TestPillar4BridgeUnhumanAndTerminalSwap:
    def test_bridge_band_0_5_to_2_0(self):
        best = _entry("BEST", 0.0, 1.4, 0.15, 0.30, lead_after=5.0)
        alt = _entry("BRIDGE", 2.0, 1.2, 0.20, 0.20, lead_after=3.0)
        pick = enigma_report_fallback_pick([best, alt], "BEST", lead=5.0, surplus_max_loss=0.0, forced_hp_guard=0.9)
        assert pick is not None and pick["gtp"] == "BRIDGE"

    def test_unhuman_best_rescue(self):
        best = _entry("BEST", 0.0, 0.3, 0.20, 0.02, lead_after=4.0)
        alt = _entry("HUMAN", 1.8, 0.2, 0.30, 0.35, lead_after=2.2)
        pick = enigma_report_fallback_pick([best, alt], "BEST", lead=4.0, surplus_max_loss=0.0, forced_hp_guard=0.9)
        assert pick is not None and pick["gtp"] == "HUMAN"

    def test_terminal_swap_thresholds_and_forced_guard(self):
        cands = [
            {"move": "D4", "pointsLost": 0.0, "visits": 200},
            {"move": "Q16", "pointsLost": 0.08, "visits": 50},
            {"move": "C3", "pointsLost": 0.04, "visits": 50},
            {"move": "pass", "pointsLost": 0.20, "visits": 30},
        ]
        hp = _hp_vec({"D4": 0.40, "Q16": 0.30, "C3": 0.15, "pass": 0.15})
        # リード >= 5.0 なら 0.10 以内OK -> Q16 (hp 0.30)
        assert enigma_terminal_swap(cands, "B", hp, SIZE, lead=8.0, forced_hp_guard=0.9)[:2] == ("Q16", 0.08)
        # 接戦（lead < 5.0）なら 0.05 以内 -> C3 (0.04)
        assert enigma_terminal_swap(cands, "B", hp, SIZE, lead=2.0, forced_hp_guard=0.9)[:2] == ("C3", 0.04)
        # 本命 >= forced_hp_guard なら見送り
        hp_forced = _hp_vec({"D4": 0.92, "Q16": 0.05, "C3": 0.03})
        assert enigma_terminal_swap(cands, "B", hp_forced, SIZE, lead=8.0, forced_hp_guard=0.9) is None

    def test_terminal_swap_requires_at_least_10_visits(self):
        assert ENIGMA_REPORT_TERMINAL_MIN_VISITS == 10
        hp = _hp_vec({"D4": 0.40, "Q16": 0.30, "C3": 0.20, "E5": 0.10, "pass": 0.05})
        # visits=9 や visits 欠落は不採用、visits=10 は採用
        cands_low = [
            {"move": "D4", "pointsLost": 0.0, "visits": 200},
            {"move": "Q16", "pointsLost": 0.02, "visits": 9},
            {"move": "C3", "pointsLost": 0.02},  # visits 欠落
            {"move": "pass", "pointsLost": 0.20, "visits": 30},
        ]
        assert enigma_terminal_swap(cands_low, "B", hp, SIZE, lead=8.0, forced_hp_guard=0.9) is None
        cands_ok = cands_low + [{"move": "E5", "pointsLost": 0.03, "visits": 10}]
        assert enigma_terminal_swap(cands_ok, "B", hp, SIZE, lead=8.0, forced_hp_guard=0.9)[:2] == ("E5", 0.03)
