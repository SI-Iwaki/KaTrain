# tests/test_ai_enigma_report_lowering.py
"""難解＋13/19路の終局レポート引き下げ（target_accuracy / surplus_trap_max_loss / forced_hp_guard）のテスト（KataGo/Kivy 不要）。"""

import gettext
import os
import random
import types

import pytest

from katrain.core.ai import (
    ENIGMA9_MIN_DELTA_E,
    ENIGMA9_NATURAL_FORCED_HP,
    ENIGMA9_NATURAL_TRAP_E,
    ENIGMA_REPORT_ABS_TRAP_E,
    ENIGMA_REPORT_SURPLUS_RESERVE,
    ENIGMA_REPORT_EASY_FIND,
    ENIGMA_REPORT_SURPLUS_E_RATIO,
    ENIGMA_REPORT_SURPLUS_RESERVE_13,
    ENIGMA_REPORT_TRAP_KEEP,
    ENIGMA_REPORT_TRAP_KEEP_13,
    ENIGMA_REPORT_TRAP_KEEP_19,
    ENIGMA_REPORT_TERMINAL_MIN_VISITS,
    ENIGMA_REPORT_NAT_HP_REF,
    ENIGMA_REPORT_W_DECEPTIVE_NAT,
    Enigma9PlusStrategy,
    Enigma13PlusStrategy,
    Enigma19PlusStrategy,
    Enigma19Strategy,
    enigma9_deceptive_natural_score,
    enigma9_delta_e_filter,
    enigma9_net_score,
    enigma9_rarity,
    enigma_deficit_pick,
    enigma_inject_human_candidates,
    enigma_live_report,
    enigma_report_fallback_pick,
    enigma_report_keep_trap,
    enigma_report_nat_gate,
    enigma_report_reply_rare_scale,
    enigma_report_ring_trap,
    enigma_surplus_cap,
    enigma_surplus_probe_picks,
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
        # lead=13.0: 19路 reserve 10 -> surplus 3.0 -> cap=min(8, max(2.5, 1.95), 3.0)=2.5 < 4.0 で不採用
        #            13路 reserve 6  -> surplus 7.0 -> cap=min(8, max(2.5, 4.55), 7.0)=4.55 >= 4.0 で採用
        best_big = _entry("BEST", 0.0, 3.0, 0.10, 0.30, lead_after=13.0)
        trap_big = _entry("TRAP", 4.0, 3.0, 0.10, 0.25, lead_after=9.0)
        assert enigma_report_fallback_pick(
            [best_big, trap_big], "BEST",
            lead=13.0, surplus_max_loss=8.0, forced_hp_guard=0.9, need_acc_drop=True,
            surplus_reserve=ENIGMA_REPORT_SURPLUS_RESERVE,
        ) is None
        pick_13 = enigma_report_fallback_pick(
            [best_big, trap_big], "BEST",
            lead=13.0, surplus_max_loss=8.0, forced_hp_guard=0.9, need_acc_drop=True,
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
        # 旧版の抜け道（損 2.5 目以内なら確保ラインを割ってもよい）は塞いだ: 残り 5.5 < 6.0 は不採用
        trap_cheap = _entry("TRAP", 2.0, 3.0, 0.10, 0.25, lead_after=5.5)
        assert enigma_report_fallback_pick(
            [best_big, trap_cheap], "BEST",
            lead=13.0, surplus_max_loss=8.0, forced_hp_guard=0.9, need_acc_drop=True,
            surplus_reserve=ENIGMA_REPORT_SURPLUS_RESERVE_13,
        ) is None

    def test_jp_help_includes_lowering_tips_for_13plus_and_19plus(self):
        locale_dir = os.path.join(os.path.dirname(find_package_resource("katrain/i18n/__init__.py")), "locales")
        t = gettext.translation("katrain", locale_dir, languages=["jp"]).gettext
        for strategy, keys in (("ai:enigma13plus", KEYS_13), ("ai:enigma19plus", KEYS_19)):
            rendered = ai_help.compose_ai_help(strategy, list(keys), t).replace("\u00a0", " ")
            assert "【終局レポート（最善手一致率・正確度）を下げる推奨設定】" in rendered
            assert "勝ちを優先する場合" in rendered  # 第3世代 Task C で推奨値を 2 組に分けた
            assert "一致率・正確度を下げる場合" in rendered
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

        # 半強制帯（第3世代 Task A で hp 3%〈局所 2%〉・find <= 0.45・E >= max(0.4, 0.75 × best_E) に緩めた）
        best_80 = _entry("BEST", 0.0, 2.5, 0.08, 0.80, lead_after=22.0)
        alt_easy = _entry("EASY", 2.0, 2.4, 0.50, 0.20, lead_after=20.0)
        alt_low_e = _entry("LOWE", 2.0, 1.0, 0.15, 0.20, lead_after=20.0)
        alt_rare = _entry("RARE", 2.0, 2.4, 0.15, 0.015, lead_after=20.0, prox=0.8)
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


def _keep_ok(pick, best):
    """罠を壊さない条件（全出口共通）。"""
    eps = 1e-9
    if best["e"] >= ENIGMA9_NATURAL_TRAP_E - eps:
        return pick["e"] >= ENIGMA_REPORT_SURPLUS_E_RATIO * best["e"] - eps
    return pick["e"] >= best["e"] - ENIGMA9_MIN_DELTA_E - eps and pick["find"] <= ENIGMA_REPORT_EASY_FIND + eps


class TestV2SurplusCapAndTrapKeeping:
    """第2世代 Task 1: 余剰リードの上限（超大差の引き上げ・正確度で絞らない）と、罠を壊さない差し替え。"""

    def test_surplus_cap_scales_above_base_and_ignores_need_acc_drop(self):
        # リード +90・確保 10・surplus_trap_max_loss 12: 余剰 80 × 0.25 = 20 -> 天井は 1.5 倍の 18 で頭打ち
        assert enigma_surplus_cap(90.0, 12.0, 10.0) == pytest.approx(18.0)
        assert enigma_surplus_cap(90.0, 12.0, 10.0, in_yose=True) == pytest.approx(18.0)
        # 余剰 40 × 0.25 = 10 < 12 なら天井は設定値のまま
        assert enigma_surplus_cap(50.0, 12.0, 10.0) == pytest.approx(12.0)
        # 余剰 2 < 下限 2.5 なら余剰まで・余剰なし／OFF／リード不明は 0
        assert enigma_surplus_cap(12.0, 12.0, 10.0) == pytest.approx(2.0)
        assert enigma_surplus_cap(9.0, 12.0, 10.0) == 0.0
        assert enigma_surplus_cap(30.0, 0.0, 10.0) == 0.0
        assert enigma_surplus_cap(None, 12.0, 10.0) == 0.0
        # 割合: ヨセ前 0.75・ヨセ 0.70（余剰 10・第3世代 Task A で 0.65 / 0.55 から）
        assert enigma_surplus_cap(20.0, 12.0, 10.0) == pytest.approx(7.5)
        assert enigma_surplus_cap(20.0, 12.0, 10.0, in_yose=True) == pytest.approx(7.0)
        # aim_jigo は cap で頭打ち
        assert enigma_surplus_cap(30.0, 12.0, 10.0, cap=3.0, aim_jigo=True) == pytest.approx(3.0)
        # 超大差の引き上げは出口でも効く: 損 15 目の罠は 12 目の設定でも通る
        best = _entry("BEST", 0.0, 6.0, 0.05, 0.30, lead_after=90.0)
        heavy = _entry("HEAVY", 15.0, 6.0, 0.05, 0.25, lead_after=75.0)
        pick = enigma_report_fallback_pick(
            [best, heavy], "BEST", lead=90.0, surplus_max_loss=12.0, forced_hp_guard=0.9, need_acc_drop=True,
        )
        assert pick is not None and pick["gtp"] == "HEAVY"

    def test_fallback_no_longer_clamps_to_2_5_when_acc_target_met(self):
        # 正確度が目標に届いた後（need_acc_drop=False）も、余剰リードの範囲なら 2.5 目を超える強い罠を打てる
        best = _entry("BEST", 0.0, 5.2, 0.0, 0.30, lead_after=30.0)
        trap = _entry("TRAP", 4.2, 6.3, 0.0, 0.25, lead_after=25.8)
        for need in (True, False):
            pick = enigma_report_fallback_pick(
                [best, trap], "BEST", lead=30.0, surplus_max_loss=12.0, forced_hp_guard=0.9, need_acc_drop=need,
            )
            assert pick is not None and pick["gtp"] == "TRAP"

    def test_fallback_zero_trap_destruction_property_1000_trials(self):
        rng = random.Random(20261221)
        n_picks = 0
        for _ in range(1000):
            lead = rng.uniform(-5.0, 80.0)
            reserve = rng.choice([ENIGMA_REPORT_SURPLUS_RESERVE, ENIGMA_REPORT_SURPLUS_RESERVE_13])
            cap = rng.choice([None, 1.5, 3.0, 10.0])
            best = _entry(
                "BEST", 0.0, rng.choice([0.0, 0.2, 0.45, rng.uniform(0.5, 8.0)]), rng.uniform(0.0, 0.8),
                rng.choice([0.01, 0.05, 0.2, 0.5, 0.8]), lead_after=lead,
            )
            entries = [best]
            for i in range(rng.randint(1, 6)):
                loss = rng.uniform(0.0, 20.0)
                entries.append(_entry(
                    f"A{i}", loss, rng.uniform(0.0, 9.0), rng.uniform(0.0, 0.8), rng.uniform(0.0, 0.6),
                    lead_after=lead - loss, wr_after=rng.uniform(0.2, 1.0), prox=rng.uniform(0.0, 1.0),
                ))
            pick = enigma_report_fallback_pick(
                entries, "BEST", lead=lead, in_yose=rng.random() < 0.3, min_wr=rng.choice([0.0, 0.25]),
                surplus_max_loss=rng.choice([0.0, 8.0, 12.0]), forced_hp_guard=0.9,
                need_acc_drop=rng.random() < 0.5, cap=cap, surplus_reserve=reserve,
            )
            if pick is None:
                continue
            n_picks += 1
            assert pick["gtp"] != "BEST"
            assert _keep_ok(pick, best), (pick, best)
            # 通常上限の外の手は余剰リードの罠だけ＝残りリードは確保ライン以上
            if cap is not None and pick["loss"] > cap + 1e-9:
                assert pick["lead_after"] >= reserve - 1e-9
        assert n_picks >= 50  # 性質を見るのに十分な数の差し替えが起きていること

    def test_unhuman_best_non_trap_allows_minus_0_20_with_find_le_0_50(self):
        best = _entry("BEST", 0.0, 0.30, 0.20, 0.02, lead_after=5.0)
        ok = _entry("ALT", 1.0, 0.20, 0.30, 0.20, lead_after=4.0)
        low_e = _entry("ALT", 1.0, 0.05, 0.30, 0.20, lead_after=4.0)
        easy = _entry("ALT", 1.0, 0.20, 0.60, 0.20, lead_after=4.0)
        kw = dict(lead=5.0, surplus_max_loss=8.0, forced_hp_guard=0.9, need_acc_drop=True)
        pick = enigma_report_fallback_pick([best, ok], "BEST", **kw)
        assert pick is not None and pick["gtp"] == "ALT"
        assert enigma_report_fallback_pick([best, low_e], "BEST", **kw) is None
        assert enigma_report_fallback_pick([best, easy], "BEST", **kw) is None
        # 最善手が罠（E 2.5）なら救済先にも E >= max(1.2, 0.7 × 2.5) と find <= 0.35 が要る
        best_trap = _entry("BEST", 0.0, 2.5, 0.20, 0.02, lead_after=5.0)
        weak = _entry("ALT", 1.0, 1.5, 0.20, 0.20, lead_after=4.0)
        strong = _entry("ALT", 1.0, 1.8, 0.20, 0.20, lead_after=4.0)
        assert enigma_report_fallback_pick([best_trap, weak], "BEST", **kw) is None
        pick = enigma_report_fallback_pick([best_trap, strong], "BEST", **kw)
        assert pick is not None and pick["gtp"] == "ALT"

    def test_surplus_probe_picks_band_hp_floor_and_spread(self):
        hp = {"A": 0.30, "B": 0.20, "C": 0.10, "D": 0.06, "E": 0.50, "F": 0.01, "G": 0.40, "H": 0.30, "T": 0.30}
        cands = [
            {"gtp": "BEST", "loss": 0.0, "wr": 0.9},
            {"gtp": "G", "loss": 1.0, "wr": 0.9},  # cap の内側＝通常の候補
            {"gtp": "A", "loss": 2.0, "wr": 0.9},
            {"gtp": "T", "loss": 2.5, "wr": 0.9},  # すでに調べる手
            {"gtp": "B", "loss": 3.0, "wr": 0.9},
            {"gtp": "F", "loss": 3.5, "wr": 0.9},  # 9段 hp 1% < 5% は調べない
            {"gtp": "C", "loss": 4.0, "wr": 0.9},
            {"gtp": "H", "loss": 4.5, "wr": 0.1},  # 勝率フロア未満
            {"gtp": "D", "loss": 5.5, "wr": 0.9},
            {"gtp": "E", "loss": 6.5, "wr": 0.9},  # 帯（surplus_cap 5.0 + 余裕 1.0）の外
        ]
        own_hp_of = lambda g: hp.get(g, 0.0)
        picks = enigma_surplus_probe_picks(cands, "BEST", {"T"}, 1.5, 5.0, own_hp_of, 0.25, k=4)
        assert [c["gtp"] for c in picks] == ["A", "B", "C", "D"]
        assert enigma_surplus_probe_picks(cands, "BEST", {"T"}, 1.5, 5.0, own_hp_of, 0.25, k=2) == [
            cands[2], cands[8]
        ]
        assert enigma_surplus_probe_picks(cands, "BEST", set(), 5.0, 5.0, own_hp_of, 0.25) == []
        assert enigma_surplus_probe_picks(cands, "BEST", set(), 1.5, 5.0, own_hp_of, 0.25, k=0) == []

    def test_keep_trap_prefilter(self):
        best = _entry("BEST", 0.0, 4.0, 0.10, 0.40)
        weak = _entry("WEAK", 1.0, 2.0, 0.10, 0.30)
        easy = _entry("EASY", 1.0, 3.5, 0.60, 0.30)
        keep = _entry("KEEP", 1.0, 3.0, 0.30, 0.30)
        assert [c["gtp"] for c in enigma_report_keep_trap([best, weak, easy, keep], "BEST")] == ["BEST", "KEEP"]
        # 最善手が罠でなければそのまま
        calm = _entry("BEST", 0.0, 0.3, 0.10, 0.40)
        assert len(enigma_report_keep_trap([calm, weak, easy], "BEST")) == 3


def _fake_game(node, logs):
    return types.SimpleNamespace(
        current_node=node, board_size=SIZE, board_watch_probe_warm=False,
        katrain=types.SimpleNamespace(log=lambda msg, *a, **k: logs.append(str(msg))),
    )


def _prep(strat, fake_probe):
    strat._cancel_ponder = lambda: None
    strat._start_ponder = lambda *a, **k: None
    strat.wait_for_analysis = lambda: None
    strat._probe_children = fake_probe
    return strat


def _child(lead_b, wr_b, punish, hp_vec):
    """白番の応手表: 正しい受け R14（hp 0.10）と、R15（hp 0.90）を打つと punish 目の損。"""
    return {"clean": _clean_probe(lead_b, wr_b, [("R14", lead_b, 100), ("R15", lead_b + punish, 50)]),
            "hp": {"humanPolicy": hp_vec}}


class TestV2Wiring:
    BASE = {
        "enigma19plus_opening_humanstyle_moves": 0,
        "enigma19plus_opening_deficit_until_move": 0,
        "enigma19plus_underdog_until_move": 0,
        "enigma19plus_endgame_move": 180,
        "enigma19plus_min_winrate": 0.25,
        "enigma19plus_net_margin": 10.0,  # 通常の net 比較では外させない（出口・差し替えだけを見る）
    }

    def test_surplus_picks_routed_to_verified_all_only_and_preserve_verified_cap(self):
        """cap 2 目の手番で、生 loss 5.5 目の D16 は余剰帯の追加プローブで調べられ、出口の在庫（Reserve）にだけ入る。"""
        root = GameNode(properties={"SZ": 19, "RU": "japanese", "KM": 6.5})
        node = root.play(Move.from_gtp("D4", player="W"))
        node.analysis["root"] = {"scoreLead": 28.0, "winrate": 0.99}
        node.analysis["moves"] = {
            "Q16": {"move": "Q16", "order": 0, "prior": 0.5, "pointsLost": 0.0, "scoreLead": 28.0, "winrate": 0.99, "visits": 400},
            "C3": {"move": "C3", "order": 1, "prior": 0.2, "pointsLost": 1.2, "scoreLead": 26.8, "winrate": 0.98, "visits": 100},
            "D16": {"move": "D16", "order": 2, "prior": 0.2, "pointsLost": 5.5, "scoreLead": 22.5, "winrate": 0.95, "visits": 100},
            "E5": {"move": "E5", "order": 3, "prior": 0.1, "pointsLost": 4.0, "scoreLead": 24.0, "winrate": 0.96, "visits": 100},
        }
        node.analysis["completed"] = True
        # 9段候補の注入（hp 上位）には D16 より hp の高い盤上の点が 6 つある＝旧版は D16 を一度も読まない
        extras = ["K10", "K4", "K16", "D10", "Q10", "Q4"]
        parent_vec = _hp_vec({"Q16": 0.35, "C3": 0.30, "D16": 0.25, "E5": 0.01, **{g: 0.28 for g in extras}})
        child_hp = _hp_vec({"R14": 0.10, "R15": 0.90})
        probed = []

        def fake_probe(gtps, player, parent_hp=False):
            probed.extend(gtps)
            res = {}
            for g in gtps:
                if g == "Q16":
                    res[g] = _child(28.0, 0.99, 4.5, child_hp)
                elif g == "C3":
                    res[g] = _child(26.8, 0.98, 4.5, child_hp)
                elif g == "D16":
                    res[g] = _child(22.5, 0.95, 4.5, child_hp)
                else:
                    res[g] = _child(0.0, 0.5, 4.5, child_hp)  # 注入された点は 28 目損＝検証上限の外で落ちる
            return res, ({"humanPolicy": parent_vec} if parent_hp else None)

        logs = []
        strat = _prep(Enigma19PlusStrategy(_fake_game(node, logs), {
            **self.BASE,
            "enigma19plus_target_accuracy": 50,
            "enigma19plus_surplus_trap_max_loss": 12.0,
            "enigma19plus_forced_hp_guard": 0.9,
            "enigma19plus_max_loss": 2.0,
            "enigma19plus_large_lead_max_loss": 2.0,
        }), fake_probe)
        mv, _ = strat.generate_move()
        assert mv.gtp() == "D16"
        assert "D16" in probed and "E5" not in probed  # hp 1% < 5% の手は余剰帯でも読まない
        assert any("Surplus:" in m and "D16" in m for m in logs)
        assert any(m.find("Reserve D16") >= 0 and "surplus probe" in m for m in logs)
        assert not any("Score D16" in m for m in logs)  # 通常の net 比較には入らない
        assert any("Report fallback: played D16" in m for m in logs)

    def _winning_setup(self, with_keeper, keeper_punish=4.0):
        root = GameNode(properties={"SZ": 19, "RU": "japanese", "KM": 6.5})
        node = root.play(Move.from_gtp("D4", player="W"))
        node.analysis["root"] = {"scoreLead": 28.0, "winrate": 0.99}
        moves = {
            "Q16": {"move": "Q16", "order": 0, "prior": 0.5, "pointsLost": 0.0, "scoreLead": 28.0, "winrate": 0.99, "visits": 400},
            "C3": {"move": "C3", "order": 1, "prior": 0.3, "pointsLost": 1.0, "scoreLead": 27.0, "winrate": 0.99, "visits": 100},
        }
        if with_keeper:
            moves["K10"] = {"move": "K10", "order": 2, "prior": 0.2, "pointsLost": 1.5, "scoreLead": 26.5, "winrate": 0.99, "visits": 100}
        node.analysis["moves"] = moves
        node.analysis["completed"] = True
        parent_vec = _hp_vec({"Q16": 0.35, "C3": 0.30, **({"K10": 0.20} if with_keeper else {})})
        child_hp = _hp_vec({"R14": 0.10, "R15": 0.90})

        def fake_probe(gtps, player, parent_hp=False):
            res = {}
            for g in gtps:
                if g == "Q16":
                    res[g] = _child(28.0, 0.99, 4.5, child_hp)  # 最善手は E ~4 の罠
                elif g == "C3":
                    res[g] = _child(27.0, 0.99, 0.0, child_hp)  # 自然だが罠でない手
                elif g == "K10":
                    res[g] = _child(26.5, 0.99, keeper_punish, child_hp)  # 同じくらい受けにくい罠（既定）
                else:
                    res[g] = _child(0.0, 0.5, 4.5, child_hp)
            return res, ({"humanPolicy": parent_vec} if parent_hp else None)

        return node, fake_probe

    def _winning_strat(self, node, fake_probe, logs, report_on, cls=Enigma19PlusStrategy):
        settings = {
            **self.BASE,
            "enigma19plus_winning_natural_lead": 10.0,
            "enigma19plus_winning_natural_loss": 2.0,
            "enigma19plus_max_loss": 10.0,
            "enigma19plus_large_lead_max_loss": 14.0,
        }
        if report_on:
            settings["enigma19plus_target_accuracy"] = 50  # 余剰リードの罠は OFF（出口は E ~4 の最善手で見送る）
        return _prep(cls(_fake_game(node, logs), settings), fake_probe)

    def test_winning_natural_does_not_destroy_trap_when_report_active(self):
        node, fake_probe = self._winning_setup(with_keeper=False)
        logs = []
        mv, _ = self._winning_strat(node, fake_probe, logs, report_on=True).generate_move()
        assert mv.gtp() != "C3"
        assert not any("Natural: played C3" in m for m in logs)
        # 同じくらい受けにくい罠があれば、勝勢の差し替えはそちらへ替える
        node, fake_probe = self._winning_setup(with_keeper=True)
        logs = []
        mv, _ = self._winning_strat(node, fake_probe, logs, report_on=True).generate_move()
        assert mv.gtp() == "K10"
        assert any("Natural: played K10" in m for m in logs)

    def test_winning_natural_unchanged_when_report_off(self):
        # レポート引き下げ OFF（パッケージ既定）は従来どおり罠でも自然な手へ替える＝ビット同一
        node, fake_probe = self._winning_setup(with_keeper=False)
        logs = []
        mv, _ = self._winning_strat(node, fake_probe, logs, report_on=False).generate_move()
        assert mv.gtp() == "C3"
        assert any("Natural: played C3" in m for m in logs)


class TestTrapKeep13:
    """13路だけ「罠を壊さない」条件を緩める（2026-12-21・要求 E に天井 1.25・受けやすい手の禁止は維持・勝勢の差し替えの絶対救済）。"""

    def test_class_attributes(self):
        assert Enigma13PlusStrategy.TRAP_KEEP is ENIGMA_REPORT_TRAP_KEEP_13
        assert Enigma19PlusStrategy.TRAP_KEEP is ENIGMA_REPORT_TRAP_KEEP_19

    def test_keep_trap_13_rescues_hard_moves_next_to_huge_trap(self):
        # 実戦の例（13路・劣勢演出 50 手の比較）: 最善手 K7 は E 7.99。19路の条件（0.7 倍＝5.59）では A3 も落ちる
        best = _entry("K7", 0.0, 7.99, 0.00, 0.30)
        a3 = _entry("A3", 0.5, 5.35, 0.03, 0.20)
        h3 = _entry("H3", 0.5, 2.04, 0.01, 0.20)
        m5 = _entry("M5", 0.8, 0.95, 0.01, 0.20)   # E < 1.25 だが find 1% ＝絶対救済
        mid = _entry("MID", 0.5, 1.30, 0.40, 0.20)  # E >= 1.25・find <= 0.45
        easy = _entry("EASY", 0.5, 3.00, 0.60, 0.20)  # 受けやすい手は残さない
        weak = _entry("WEAK", 0.5, 0.20, 0.10, 0.20)  # E < 0.30
        half = _entry("HALF", 0.5, 1.30, 0.48, 0.20)  # find 0.45 超・絶対救済の 0.25 も超える
        ents = [best, a3, h3, m5, mid, easy, weak, half]
        got13 = [c["gtp"] for c in enigma_report_keep_trap(ents, "K7", ENIGMA_REPORT_TRAP_KEEP_13)]
        assert got13 == ["K7", "A3", "H3", "M5", "MID"]
        assert [c["gtp"] for c in enigma_report_keep_trap(ents, "K7")] == ["K7"]
        # find の上限は最善手が受けやすくても 0.50 で頭打ち
        best_easy = _entry("B", 0.0, 3.0, 0.70, 0.30)
        alt = _entry("ALT", 0.5, 2.0, 0.55, 0.20)
        assert [c["gtp"] for c in enigma_report_keep_trap([best_easy, alt], "B", ENIGMA_REPORT_TRAP_KEEP_13)] == ["B"]

    def test_fallback_13_requires_at_most_1_25(self):
        best = _entry("BEST", 0.0, 8.0, 0.00, 0.30, lead_after=30.0)
        trap = _entry("TRAP", 3.0, 1.30, 0.10, 0.20, lead_after=27.0)
        kw = dict(lead=30.0, surplus_max_loss=8.0, forced_hp_guard=0.9, need_acc_drop=True,
                  surplus_reserve=ENIGMA_REPORT_SURPLUS_RESERVE_13)
        assert enigma_report_fallback_pick([best, trap], "BEST", **kw) is None
        pick = enigma_report_fallback_pick([best, trap], "BEST", trap_keep=ENIGMA_REPORT_TRAP_KEEP_13, **kw)
        assert pick is not None and pick["gtp"] == "TRAP"
        low = _entry("TRAP", 3.0, 1.20, 0.10, 0.20, lead_after=27.0)
        assert enigma_report_fallback_pick([best, low], "BEST", trap_keep=ENIGMA_REPORT_TRAP_KEEP_13, **kw) is None

    def test_fallback_13_property_never_easy_and_keeps_capped_ratio(self):
        rng = random.Random(1321)
        n_picks = 0
        for _ in range(1000):
            lead = rng.uniform(-5.0, 60.0)
            cap = rng.choice([None, 1.5, 3.0, 8.0])
            best = _entry("BEST", 0.0, rng.choice([0.0, 0.3, rng.uniform(0.5, 8.0)]), rng.uniform(0.0, 0.9),
                          rng.choice([0.02, 0.2, 0.5, 0.8]), lead_after=lead)
            ents = [best]
            for i in range(rng.randint(1, 6)):
                loss = rng.uniform(0.0, 12.0)
                ents.append(_entry(f"A{i}", loss, rng.uniform(0.0, 8.0), rng.uniform(0.0, 0.9), rng.uniform(0.0, 0.6),
                                   lead_after=lead - loss, prox=rng.uniform(0.0, 1.0)))
            pick = enigma_report_fallback_pick(
                ents, "BEST", lead=lead, in_yose=rng.random() < 0.3, surplus_max_loss=rng.choice([0.0, 8.0]),
                forced_hp_guard=0.9, need_acc_drop=rng.random() < 0.5, cap=cap,
                surplus_reserve=ENIGMA_REPORT_SURPLUS_RESERVE_13, trap_keep=ENIGMA_REPORT_TRAP_KEEP_13,
            )
            if pick is None:
                continue
            n_picks += 1
            assert pick["find"] <= max(0.5, best["find"]) + 1e-9
            if best["e"] >= ENIGMA9_NATURAL_TRAP_E:
                assert pick["e"] >= 0.5 * min(best["e"], 2.5) - 1e-9
            else:
                assert pick["e"] >= best["e"] - ENIGMA9_MIN_DELTA_E - 1e-9
        assert n_picks >= 50

    def test_default_profile_matches_19_rules(self):
        # trap_keep を省いたときと既定の組を渡したときは同じ手を選ぶ（19路はビット同一）
        rng = random.Random(7)
        for _ in range(300):
            lead = rng.uniform(0.0, 60.0)
            best = _entry("BEST", 0.0, rng.uniform(0.0, 8.0), rng.uniform(0.0, 0.6), rng.choice([0.05, 0.3, 0.8]),
                          lead_after=lead)
            ents = [best] + [
                _entry(f"A{i}", (l := rng.uniform(0, 12)), rng.uniform(0, 8), rng.uniform(0, 0.9), rng.uniform(0, 0.6),
                       lead_after=lead - l)
                for i in range(4)
            ]
            kw = dict(lead=lead, surplus_max_loss=12.0, forced_hp_guard=0.9, need_acc_drop=True, cap=3.0)
            assert enigma_report_fallback_pick(ents, "BEST", **kw) == enigma_report_fallback_pick(
                ents, "BEST", trap_keep=ENIGMA_REPORT_TRAP_KEEP, **kw
            )
            assert enigma_report_keep_trap(ents, "BEST") == enigma_report_keep_trap(ents, "BEST", ENIGMA_REPORT_TRAP_KEEP)

    def test_trap_keep_reaches_both_call_sites(self):
        # 盤の条件の組はクラス属性 TRAP_KEEP から勝勢の差し替えと出口の両方へ渡る（19路の盤に 13路の組を載せて確かめる）
        class Keep13On19(Enigma19PlusStrategy):
            TRAP_KEEP = ENIGMA_REPORT_TRAP_KEEP_13

        class Keep1On19(Enigma19PlusStrategy):  # 第2世代 Task 1 の組（関数の既定）
            TRAP_KEEP = ENIGMA_REPORT_TRAP_KEEP

        w = TestV2Wiring()
        for punish in (1.6, 0.45):  # E ~1.4（0.7 倍には届かず 1.25 以上）／E ~0.4（絶対救済: E >= 0.30・find 0.10）
            node, fake_probe = w._winning_setup(with_keeper=True, keeper_punish=punish)
            logs = []
            mv, _ = w._winning_strat(node, fake_probe, logs, report_on=True, cls=Keep1On19).generate_move()
            assert mv.gtp() != "K10", punish
            # 19路の組（2026-12-21）: E ~1.4 は 0.6 × min(4, 3) = 1.8 に届かないが、E >= 0.80・find 0.10 の絶対救済で残る
            node, fake_probe = w._winning_setup(with_keeper=True, keeper_punish=punish)
            logs = []
            mv, _ = w._winning_strat(node, fake_probe, logs, report_on=True).generate_move()
            assert (mv.gtp() == "K10") == (punish == 1.6), (punish, [m for m in logs if "Natural" in m or "fallback" in m])
            node, fake_probe = w._winning_setup(with_keeper=True, keeper_punish=punish)
            logs = []
            mv, _ = w._winning_strat(node, fake_probe, logs, report_on=True, cls=Keep13On19).generate_move()
            assert mv.gtp() == "K10", (punish, [m for m in logs if "Natural" in m or "fallback" in m])
            assert any("Natural: played K10" in m for m in logs)
        # 受けやすい手（C3 は罠でない）は 13路の組でも残らない
        node, fake_probe = w._winning_setup(with_keeper=False)
        logs = []
        mv, _ = w._winning_strat(node, fake_probe, logs, report_on=True, cls=Keep13On19).generate_move()
        assert mv.gtp() != "C3"

    def test_trap_keep_reaches_fallback_call_site(self, monkeypatch):
        import katrain.core.ai as ai_mod

        seen = []
        real = ai_mod.enigma_report_fallback_pick

        def spy(*a, **k):
            seen.append(k.get("trap_keep"))
            return real(*a, **k)

        monkeypatch.setattr(ai_mod, "enigma_report_fallback_pick", spy)
        monkeypatch.setattr(Enigma19PlusStrategy, "TRAP_KEEP", ENIGMA_REPORT_TRAP_KEEP_13)
        TestV2Wiring().test_surplus_picks_routed_to_verified_all_only_and_preserve_verified_cap()
        assert seen and all(tk is ENIGMA_REPORT_TRAP_KEEP_13 for tk in seen)


class TestDeceptiveNaturalScore:
    """第2世代 Task 2: レポート引き下げ ON の net は own_rare の代わりに擬装自然度、reply_rare は E で減らす。"""

    def test_report_off_prefers_rare_but_report_on_prefers_natural(self):
        rare = dict(loss=1.0, e_punish=2.0, reply_findability=0.10, own_hp=0.012)
        natural = dict(loss=1.0, e_punish=2.0, reply_findability=0.10, own_hp=0.25)
        assert enigma9_net_score(**rare) > enigma9_net_score(**natural)  # 従来: 9段が打たない手ほど加点
        assert enigma9_deceptive_natural_score(**natural) > enigma9_deceptive_natural_score(**rare)
        # 差は擬装自然度だけ（0.45 × (1 − 0.012 / 0.20)）
        diff = enigma9_deceptive_natural_score(**natural) - enigma9_deceptive_natural_score(**rare)
        assert diff == pytest.approx(ENIGMA_REPORT_W_DECEPTIVE_NAT * (1 - 0.012 / ENIGMA_REPORT_NAT_HP_REF))

    def test_best_move_gets_no_natural_bonus(self):
        # 最善手は呼び出し側が w_nat=0 を渡す＝E + reply_rare − 損だけ（own_hp に依らない）
        a = enigma9_deceptive_natural_score(0.0, 2.0, 0.10, 0.012, w_nat=0.0)
        b = enigma9_deceptive_natural_score(0.0, 2.0, 0.10, 0.60, w_nat=0.0)
        assert a == b == pytest.approx(2.0 + enigma9_rarity(0.10))

    def test_reply_rare_scales_down_for_small_e(self):
        def reply_part(e):
            return enigma9_deceptive_natural_score(0.0, e, 0.10, 0.0, w_nat=0.0) - e

        full = enigma9_rarity(0.10)
        assert reply_part(0.35) == pytest.approx(0.35 * full)
        assert reply_part(1.50) == pytest.approx(1.0 * full)
        assert reply_part(1.00) == pytest.approx(1.0 * full)
        assert reply_part(0.05) == pytest.approx(0.25 * full)  # 下限 0.25 倍
        assert enigma_report_reply_rare_scale(None) == 0.25

    def test_natural_bonus_fades_for_easy_replies(self):
        def nat(find, hp=0.30, locality=1.0):
            return enigma9_deceptive_natural_score(0.0, 2.0, find, hp, locality=locality) - (
                enigma9_deceptive_natural_score(0.0, 2.0, find, hp, w_nat=0.0)
            )

        assert nat(0.10) == pytest.approx(ENIGMA_REPORT_W_DECEPTIVE_NAT)
        assert nat(0.50) == pytest.approx(ENIGMA_REPORT_W_DECEPTIVE_NAT)
        assert nat(0.675) == pytest.approx(ENIGMA_REPORT_W_DECEPTIVE_NAT * 0.5)
        assert nat(0.85) == 0.0
        assert nat(0.95) == 0.0
        assert nat(0.10, hp=0.10) == pytest.approx(ENIGMA_REPORT_W_DECEPTIVE_NAT * 0.5)  # 0.20 未満は比例
        assert nat(0.10, locality=0.5) == pytest.approx(ENIGMA_REPORT_W_DECEPTIVE_NAT * 0.5)
        assert enigma_report_nat_gate(None) == 1.0

    def test_ring_trap_rule(self):
        assert enigma_report_ring_trap(0.6, 1.0, 0.45) is True
        assert enigma_report_ring_trap(0.6, 1.0, 0.55) is False  # 受けやすい手は E が増えても罠と出さない
        assert enigma_report_ring_trap(0.6, 1.0, 0.50) is False
        assert enigma_report_ring_trap(0.1, 2.0, 0.25) is True  # 強い罠は E の上積みが無くても罠
        assert enigma_report_ring_trap(-1.0, 2.5, 0.10) is True
        assert enigma_report_ring_trap(None, 2.5, 0.10) is True
        assert enigma_report_ring_trap(0.1, 1.9, 0.10) is False
        assert enigma_report_ring_trap(0.1, 2.5, 0.30) is False
        assert enigma_report_ring_trap(None, 1.0, 0.10) is False


class TestDeceptiveNaturalWiring:
    """着手生成の配線: ON は擬装自然度の net で挑戦者を選び、OFF は従来の net（新しい関数を呼ばない）。"""

    BASE = {
        "enigma19plus_opening_humanstyle_moves": 0,
        "enigma19plus_opening_deficit_until_move": 0,
        "enigma19plus_underdog_until_move": 0,
        "enigma19plus_endgame_move": 180,
        "enigma19plus_min_winrate": 0.25,
        "enigma19plus_net_margin": 0.0,
        "enigma19plus_locality_stddev": 0.0,
        "enigma19plus_winning_natural_lead": 0.0,
        "enigma19plus_max_loss": 10.0,
        "enigma19plus_large_lead_max_loss": 14.0,
    }

    def _setup(self, correct_hp=0.10):
        """黒番・リード 28 目。最善手 Q16 は罠でない（E 0）。K10（hp 1.2%）と C3（hp 25%）は同じ 1 目損・同じ罠。"""
        root = GameNode(properties={"SZ": 19, "RU": "japanese", "KM": 6.5})
        node = root.play(Move.from_gtp("D4", player="W"))
        node.analysis["root"] = {"scoreLead": 28.0, "winrate": 0.99}
        node.analysis["moves"] = {
            "Q16": {"move": "Q16", "order": 0, "prior": 0.5, "pointsLost": 0.0, "scoreLead": 28.0, "winrate": 0.99, "visits": 400},
            "C3": {"move": "C3", "order": 1, "prior": 0.2, "pointsLost": 1.0, "scoreLead": 27.0, "winrate": 0.99, "visits": 100},
            "K10": {"move": "K10", "order": 2, "prior": 0.2, "pointsLost": 1.0, "scoreLead": 27.0, "winrate": 0.99, "visits": 100},
        }
        node.analysis["completed"] = True
        parent_vec = _hp_vec({"Q16": 0.40, "C3": 0.25, "K10": 0.012})
        child_hp = _hp_vec({"R14": correct_hp, "R15": 1.0 - correct_hp})

        def fake_probe(gtps, player, parent_hp=False):
            res = {}
            for g in gtps:
                if g == "Q16":
                    res[g] = _child(28.0, 0.99, 0.0, child_hp)
                elif g in ("C3", "K10"):
                    res[g] = _child(27.0, 0.99, 4.0, child_hp)
                else:
                    res[g] = _child(0.0, 0.5, 4.0, child_hp)
            return res, ({"humanPolicy": parent_vec} if parent_hp else None)

        return node, fake_probe

    def _run(self, report_on, correct_hp=0.10):
        node, fake_probe = self._setup(correct_hp)
        settings = dict(self.BASE)
        if report_on:
            settings["enigma19plus_target_accuracy"] = 50
        logs = []
        strat = _prep(Enigma19PlusStrategy(_fake_game(node, logs), settings), fake_probe)
        mv, _ = strat.generate_move()
        return mv.gtp(), strat, logs

    def test_report_on_picks_the_natural_trap(self):
        gtp, strat, logs = self._run(report_on=True)
        assert gtp == "C3"
        assert any("Deviate: played C3" in m for m in logs)
        assert any("Score C3" in m and "(w_own=0.0)" in m and "w_nat=0.45" in m for m in logs)
        assert any("Score Q16" in m and "w_nat=0.00" in m for m in logs)  # 最善手には付けない
        assert strat.ring_decision["trap"] is True

    def test_report_off_keeps_the_rare_choice_and_never_calls_new_score(self, monkeypatch):
        import katrain.core.ai as ai_mod

        def boom(*a, **k):
            raise AssertionError("enigma9_deceptive_natural_score must not run when report lowering is OFF")

        monkeypatch.setattr(ai_mod, "enigma9_deceptive_natural_score", boom)
        gtp, strat, logs = self._run(report_on=False)
        assert gtp == "K10"
        assert not any("w_nat=" in m for m in logs)
        assert strat.ring_decision["trap"] is True

    def test_ring_hides_trap_on_easy_reply_only_when_report_on(self):
        # 正しい受け R14 の hp 0.60＝find 0.60（受けやすい）。E は 1.6 で最善手より大きい
        gtp_on, strat_on, _ = self._run(report_on=True, correct_hp=0.60)
        gtp_off, strat_off, _ = self._run(report_on=False, correct_hp=0.60)
        assert gtp_on != "Q16" and gtp_off != "Q16"
        assert strat_on.ring_decision["delta_e"] >= 0.5 and strat_on.ring_decision["trap"] is False
        assert strat_off.ring_decision["trap"] is True


class TestTrapKeep19:
    """19路の「罠を壊さない」条件の天井（2026-12-21・Gemini 案・要求 E = 0.6 × min(best_E, 3.0)・受けやすい手の禁止・絶対救済 0.80/0.20）。"""

    def test_values(self):
        tk = ENIGMA_REPORT_TRAP_KEEP_19
        assert (tk["ratio"], tk["e_cap"], tk["min_e"], tk["semi_ratio"]) == (0.60, 3.0, 1.0, 0.65)
        assert tk["easy_find_follows_best"] is True
        assert (tk["keep_find"], tk["keep_find_max"], tk["abs_e"], tk["abs_find"]) == (0.40, 0.50, 0.80, 0.20)

    def test_keep_trap_19_keeps_hard_natural_traps_next_to_huge_trap(self):
        # 最善手の E 7.6: Task 1（0.7 倍＝5.32）は自然な罠を全部落とす。19路の組は 1.8 以上で受けにくい手を残す
        best = _entry("BEST", 0.0, 7.60, 0.05, 0.30)
        trap = _entry("TRAP", 1.0, 2.41, 0.00, 0.40)   # E >= 1.8・find 0
        tight = _entry("TIGHT", 1.0, 1.79, 0.30, 0.40)  # E < 1.8・find > 0.20 で絶対救済にも届かない
        small = _entry("SMALL", 1.0, 0.85, 0.15, 0.40)  # E >= 0.80・find <= 0.20 ＝絶対救済
        easy = _entry("EASY", 1.0, 3.00, 0.45, 0.40)   # find > min(0.50, max(0.40, 0.10)) = 0.40 は残さない
        ents = [best, trap, tight, small, easy]
        got = [c["gtp"] for c in enigma_report_keep_trap(ents, "BEST", ENIGMA_REPORT_TRAP_KEEP_19)]
        assert got == ["BEST", "TRAP", "SMALL"]
        assert [c["gtp"] for c in enigma_report_keep_trap(ents, "BEST")] == ["BEST"]

    def test_fallback_19_requires_capped_ratio_and_not_easy(self):
        best = _entry("BEST", 0.0, 7.6, 0.00, 0.30, lead_after=40.0)
        kw = dict(lead=40.0, surplus_max_loss=12.0, forced_hp_guard=0.9, need_acc_drop=True)
        trap = _entry("TRAP", 3.0, 1.90, 0.05, 0.20, lead_after=37.0)
        assert enigma_report_fallback_pick([best, trap], "BEST", **kw) is None
        pick = enigma_report_fallback_pick([best, trap], "BEST", trap_keep=ENIGMA_REPORT_TRAP_KEEP_19, **kw)
        assert pick is not None and pick["gtp"] == "TRAP"
        low = _entry("TRAP", 3.0, 1.70, 0.05, 0.20, lead_after=37.0)  # < 0.6 × 3.0
        assert enigma_report_fallback_pick([best, low], "BEST", trap_keep=ENIGMA_REPORT_TRAP_KEEP_19, **kw) is None
        easy = _entry("TRAP", 3.0, 2.50, 0.55, 0.20, lead_after=37.0)  # 受けやすい手は罠の手番でも替えない
        assert enigma_report_fallback_pick([best, easy], "BEST", trap_keep=ENIGMA_REPORT_TRAP_KEEP_19, **kw) is None


# ---- 第2世代 Task 3: 序盤の劣勢を劣勢演出の罠の後へ回す・難解度重み付きの選び方・確定廃棄プローブの削減 ----
import importlib.util as _ilu  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

import katrain.core.ai as _ai3  # noqa: E402


def _load_test_module(name, alias):
    spec = _ilu.spec_from_file_location(alias, _Path(__file__).with_name(name))
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_OD = _load_test_module("test_ai_enigma_opening_deficit.py", "_od_helpers_task3")
_UD = _load_test_module("test_ai_enigma_underdog.py", "_ud_helpers_task3")


def _dentry(gtp, loss, own_hp, e, find, best_lead=0.0):
    return {"gtp": gtp, "loss": loss, "lead": best_lead - loss, "own_hp": own_hp, "e": e, "find": find}


class TestDeficitHardMode:
    """`enigma_deficit_pick(hard_mode=True)`: 受けやすい損な手で劣勢を作らない・中くらいの罠を壊さない。"""

    def test_hard_mode_false_is_the_default(self):
        rng = random.Random(3)
        for _ in range(500):
            best = _dentry("B", 0.0, rng.choice([0.2, 0.55, 0.8]), rng.uniform(0.0, 2.5), rng.uniform(0.0, 1.0))
            ents = [best] + [
                _dentry(f"A{i}", rng.uniform(0.0, 16.0), rng.uniform(0.0, 0.6), rng.uniform(0.0, 4.0), rng.uniform(0.0, 1.0))
                for i in range(rng.randint(1, 6))
            ]
            semi = rng.random() < 0.3
            assert enigma_deficit_pick(ents, "B", 10.0, 15.0, semi_forced=semi) == enigma_deficit_pick(
                ents, "B", 10.0, 15.0, semi_forced=semi, hard_mode=False
            )

    def test_middle_trap_of_the_best_move_is_kept(self):
        best = _dentry("B", 0.0, 0.3, 1.5, 0.20)
        weak = _dentry("WEAK", 2.0, 0.3, 0.8, 0.10)    # E < 0.7 × 1.5
        kept = _dentry("KEPT", 1.0, 0.3, 1.1, 0.25)    # E >= 1.05・find <= max(0.35, 0.25)
        easy = _dentry("EASYF", 2.0, 0.3, 1.2, 0.40)   # find > 0.35
        pick, _g = enigma_deficit_pick([best, weak, kept, easy], "B", 10.0, hard_mode=True)
        assert pick["gtp"] == "KEPT"
        assert enigma_deficit_pick([best, weak, easy], "B", 10.0, hard_mode=True) == (None, [])
        old, _g = enigma_deficit_pick([best, weak, kept, easy], "B", 10.0)
        assert old["gtp"] in ("WEAK", "EASYF")  # 従来は損の大きい手で罠を潰す

    def test_easy_losing_move_is_dropped_for_a_hard_one(self):
        best = _dentry("B", 0.0, 0.3, 0.4, 0.50)
        sweet = _dentry("SWEET", 4.0, 0.3, 0.3, 0.65)  # 受けやすい甘い損手
        hard = _dentry("HARD", 3.0, 0.3, 2.2, 0.15)
        old, _g = enigma_deficit_pick([best, sweet, hard], "B", 10.0)
        assert old["gtp"] == "SWEET"  # 従来は 損 + 0.5 × E = 4.15 > 4.10
        new, _g = enigma_deficit_pick([best, sweet, hard], "B", 10.0, hard_mode=True)
        assert new["gtp"] == "HARD"
        # 受けやすくても E >= 1.5 なら残る（その場合の順位は find で割り引いた損 + 0.9 × E）
        strong = _dentry("STRONG", 4.0, 0.3, 1.6, 0.60)
        new, _g = enigma_deficit_pick([best, sweet, strong], "B", 10.0, hard_mode=True)
        assert new["gtp"] == "STRONG"

    def test_ranking_discounts_the_loss_by_findability(self):
        best = _dentry("B", 0.0, 0.3, 0.2, 0.50)
        a = _dentry("A", 5.0, 0.3, 0.5, 0.45)  # 5 × (1 − 0.315) + 0.45 = 3.875
        b = _dentry("B2", 3.0, 0.3, 1.2, 0.05)  # 3 × (1 − 0.035) + 1.08 = 3.975
        pick, _g = enigma_deficit_pick([best, a, b], "B", 10.0, hard_mode=True)
        assert pick["gtp"] == "B2"
        assert enigma_deficit_pick([best, a, b], "B", 10.0)[0]["gtp"] == "A"

    def test_nothing_left_returns_none_and_keeps_the_guard_log(self):
        best = _dentry("B", 0.0, 0.55, 0.4, 0.50)
        rare = _dentry("RARE", 2.0, 0.03, 1.0, 0.10)    # 最善手が本命の手番は 4% 未満を外す（guarded・第3世代 Task B で 15% から）
        sweet = _dentry("SWEET", 2.0, 0.30, 0.3, 0.80)  # 受けやすい
        pick, guarded = enigma_deficit_pick([best, rare, sweet], "B", 10.0, hard_mode=True)
        assert pick is None and [c["gtp"] for c in guarded] == ["RARE"]

    def test_big_trap_of_the_best_move_is_still_kept_whole(self):
        best = _dentry("B", 0.0, 0.3, 2.0, 0.1)
        alt = _dentry("ALT", 2.0, 0.3, 3.0, 0.05)
        assert enigma_deficit_pick([best, alt], "B", 10.0, hard_mode=True) == (None, [])

    def test_property_picks_are_hard_and_keep_middle_traps(self):
        rng = random.Random(2112)
        n = 0
        for _ in range(3000):
            best = _dentry("B", 0.0, rng.choice([0.2, 0.55]), rng.choice([0.0, 0.4, rng.uniform(0.5, 2.5)]),
                           rng.uniform(0.0, 0.9))
            ents = [best] + [
                _dentry(f"A{i}", rng.uniform(0.0, 9.0), rng.uniform(0.04, 0.6), rng.uniform(0.0, 4.0), rng.uniform(0.0, 1.0))
                for i in range(rng.randint(1, 8))
            ]
            pick, _g = enigma_deficit_pick(ents, "B", 10.0, 8.0, hard_mode=True)
            if pick is None:
                continue
            n += 1
            assert pick["find"] < 0.5 or pick["e"] >= 1.5 - 1e-9
            if best["e"] >= 1.0:
                assert pick["e"] >= 0.7 * best["e"] - 1e-9
                assert pick["find"] <= max(0.35, best["find"] + 0.05) + 1e-9
        assert n >= 300


_P19 = "enigma19plus_"
# 延長区間（第3世代 Task B）を閉じる組: 束は ON（歯止め 0.9）だが正確度の目標も余剰の罠も無い＝need_acc_drop False、
# リード 0.5 は target_score 2.0 以下
_NO_EXTEND = {_P19 + "target_accuracy": 0, _P19 + "forced_hp_guard": 0.9}
_DEFER_ON = {
    _P19 + "opening_deficit_until_move": 50,
    _P19 + "target_accuracy": 50,
    _P19 + "underdog_until_move": 100,
    _P19 + "underdog_deficit": 3.0,
    _P19 + "opening_humanstyle_moves": 0,
}


class TestDeferOpeningDeficit:
    """`_defer_opening_deficit_for_underdog`: 全条件がそろう手番だけ序盤の劣勢を劣勢演出の罠の後へ回す。"""

    def test_all_conditions_met(self, monkeypatch):
        s, _logs, queries = _OD.make(monkeypatch, _DEFER_ON, lead=0.5)
        assert s._defer_opening_deficit_for_underdog("W") is True
        assert queries == []  # 判定はクエリ 0 本

    @pytest.mark.parametrize(
        "settings, kw, endgame",
        [
            ({_P19 + "target_accuracy": 0}, {}, False),           # レポート引き下げ OFF
            ({_P19 + "underdog_until_move": 0}, {}, False),       # 劣勢演出の罠 OFF
            ({_P19 + "underdog_until_move": 20, **_NO_EXTEND}, {}, False),  # 劣勢演出の罠の窓の外（20 手目・延長なし）
            ({}, {"depth": 3}, False),                             # 序盤の劣勢の窓の前
            (_NO_EXTEND, {"depth": 50}, False),                    # 序盤の劣勢の窓の後（延長なし）
            ({_P19 + "opening_humanstyle_moves": 30}, {}, False),  # 9段委譲の窓の中
            ({_P19 + "endgame_move": 20}, {}, False),              # ヨセ（手数）
            ({}, {}, True),                                        # ヨセ（sticky フラグ）
            ({_P19 + "aim_jigo": True}, {}, False),                # 持碁狙い
            ({}, {"lead": -0.5}, False),                           # リードしていない＝罠の窓が閉じる
            ({}, {"lead": -5.0}, False),                           # stop まで沈んだ
        ],
    )
    def test_any_missing_condition_keeps_the_old_order(self, monkeypatch, settings, kw, endgame):
        s, _logs, queries = _OD.make(monkeypatch, {**_DEFER_ON, **settings}, **kw)
        if endgame:
            s.game._enigma19plus_endgame = True
        assert s._defer_opening_deficit_for_underdog("W") is False
        assert queries == []

    def test_no_lead_reading_and_other_boards(self, monkeypatch):
        s, _logs, _q = _OD.make(monkeypatch, _DEFER_ON)
        s.cn.analysis = {"root": {}}
        assert s._defer_opening_deficit_for_underdog("W") is False
        assert Enigma19Strategy._defer_opening_deficit_for_underdog(s, "W") is False  # 基底（難解）は常に False


# 序盤の劣勢の子局面ごとの (打った後のリード, 勝率, E, find)。最善手 Q16 のリード 0.5 が基準
_HARD_TABLE = {"Q16": (0.5, 0.52, 0.2, 0.8), "C3": (-1.5, 0.35, 1.2, 0.2), "D4": (-3.0, 0.30, 0.3, 0.7)}


class TestOpeningDeficitReportActive:
    """`_opening_deficit_move` の レポート引き下げ ON の分岐（直接呼び出しでも安全・キャッシュ・確定廃棄プローブの削減）。"""

    def test_direct_call_is_safe_and_uses_hard_mode(self, monkeypatch):
        on = {**_OD.ON, _P19 + "target_accuracy": 50}
        s, logs, queries = _OD.make(monkeypatch, on, table=_HARD_TABLE)
        for attr in ("_turn_parent_hp", "_turn_probe_cache"):
            if attr in vars(s):
                delattr(s, attr)
        move, _reason = s._opening_deficit_move("W")
        assert move.gtp() == "C3"  # 受けやすい D4（損 3.5・find 0.7）ではなく受けにくい C3
        assert queries == ["Deficit hp", ["Q16", "D4", "C3"]]
        assert set(s._turn_probe_cache) == {"Q16", "D4", "C3"} and s._turn_parent_hp is not None
        off, _l, _q = _OD.make(monkeypatch, _OD.ON, table=_HARD_TABLE)
        assert off._opening_deficit_move("W")[0].gtp() == "D4"  # OFF は従来の順位（損 + 0.5 × E）

    def test_cached_parent_hp_and_children_are_reused(self, monkeypatch):
        on = {**_OD.ON, _P19 + "target_accuracy": 50}
        s, _logs, queries = _OD.make(monkeypatch, on, table=_HARD_TABLE)
        array = _OD.H._hp_array(19, _OD.HP)

        def child(g):
            return {"clean": {"moveInfos": [{"tag": g}], "tag": g}, "hp": {"humanPolicy": array}}

        s._turn_parent_hp = {"humanPolicy": array}
        s._turn_probe_cache = {"Q16": child("Q16"), "D4": child("D4")}
        assert s._opening_deficit_move("W")[0].gtp() == "C3"
        assert queries == [["C3"]]  # 親 humanSL も Q16・D4 も読み直さない
        assert set(s._turn_probe_cache) == {"Q16", "D4", "C3"}

    def test_clear_floor_skips_probes_that_would_be_dropped(self, monkeypatch):
        hp = {"Q16": 0.55, "C3": 0.12, "D4": 0.20}
        table = {"Q16": (0.5, 0.52, 0.2, 0.8), "C3": (-1.5, 0.35, 1.2, 0.2), "D4": (-0.5, 0.45, 1.0, 0.2)}
        on = {**_OD.ON, _P19 + "target_accuracy": 50}
        # 束 ON の下限は 4%（第3世代 Task B）: hp 3% の C3 は読まない
        s, logs, queries = _OD.make(monkeypatch, on, hp={**hp, "C3": 0.03}, table=table)
        assert s._opening_deficit_move("W")[0].gtp() == "D4"
        assert queries == ["Deficit hp", ["Q16", "D4"]]
        assert not any("guard dropped" in m for m in logs)
        # OFF は従来どおり読んでから外してログに残す
        s, logs, queries = _OD.make(monkeypatch, _OD.ON, hp=hp, table=table)
        assert s._opening_deficit_move("W")[0].gtp() == "D4"
        assert queries == ["Deficit hp", ["Q16", "D4", "C3"]]
        assert any("Deficit: guard dropped [('C3', 0.12)]" in m for m in logs)


_P13 = "enigma13plus_"
_UD_ON = {
    _P13 + "underdog_until_move": 50,
    _P13 + "underdog_deficit": 2.0,
    _P13 + "opening_deficit_until_move": 50,
    _P13 + "opening_deficit_stop": 10.0,
    _P13 + "opening_deficit_limit": 10.0,
    _P13 + "target_accuracy": 50,
    _P13 + "gamble_until_move": 0,
    _P13 + "min_own_hp": 0.0,
}


def _deferred_strategy(settings, parent_hp=None, **kw):
    """13路＋・黒 +3 目・30 手目（劣勢演出の罠の窓の中）。G7 は応じられたら g7_lead の本物の罠（`_underdog_strategy`）。"""
    s, logs = _UD._underdog_strategy(Enigma13PlusStrategy, "enigma13plus", settings, **kw)
    s.cn.nodes_from_root = []
    s._start_ponder = lambda *a, **k: None
    s.run_queries = []

    def run_query(label, **k):
        s.run_queries.append(label)
        return None

    s._run_query = run_query
    if parent_hp is not None:
        inner = s._probe_children

        def probe(gtps, player, parent_hp_flag=False):
            probes, parent = inner(gtps, player, parent_hp_flag)
            if parent is not None:
                parent = {"humanPolicy": _UD._hp(13, parent_hp)}
            return probes, parent

        s._probe_children = lambda gtps, player, parent_hp=False: probe(gtps, player, parent_hp)
    return s, logs


class TestDeferredDeficitEndToEnd:
    def test_underdog_trap_wins_the_turn(self):
        s, logs = _deferred_strategy(_UD_ON)
        move, _thoughts = s.generate_move()
        assert move.gtp() == "G7"
        assert any("Deficit: deferred to the underdog trap" in m for m in logs)
        assert any("Underdog: played G7" in m for m in logs)
        assert "Deficit hp" not in s.run_queries and not any("Deficit: played" in m for m in logs)

    def test_no_underdog_trap_falls_to_the_deficit_with_the_turn_cache(self):
        # G7 は応じられても +0.3 目＝劣勢演出の罠の資格なし。序盤の劣勢が同じ手番のキャッシュで G7 を選ぶ
        hp = {"D4": 0.45, "K10": 0.20, "H8": 0.20, "G7": 0.05}
        s, logs = _deferred_strategy(_UD_ON, parent_hp=hp, g7_lead=0.3)
        move, _thoughts = s.generate_move()
        assert any("Underdog: band" in m and "qualifiers=[]" in m for m in logs)
        assert any("Deficit: played G7" in m for m in logs), [m for m in logs if "Deficit" in m]
        assert move.gtp() == "G7" and s.ring_decision["kind"] == "deficit"
        assert "Deficit hp" not in s.run_queries  # 親 humanSL は罠の探索が取ったものを使う
        flat = [g for batch in s.probed for g in batch]
        assert len(flat) == len(set(flat))  # 同じ子局面を二度読まない

    def test_closed_underdog_window_keeps_the_old_order(self):
        s, logs = _deferred_strategy({**_UD_ON, _P13 + "underdog_until_move": 0})
        s.generate_move()
        assert not any("deferred" in m for m in logs)
        assert s.run_queries[:1] == ["Deficit hp"]  # 従来どおり序盤の劣勢が先（humanSL が無いので打たない）


# ---- 劣勢演出の罠の自然さ（束 ON のときだけ 1% 床＋擬装自然度の加点・2026-12-21 Gemini 案）----
from katrain.core.ai import (  # noqa: E402
    ENIGMA_REPORT_UNDERDOG_MIN_HP,
    enigma9_underdog_pick,
    enigma9_underdog_probe_picks,
)

_UD_REPORT_KW = {"min_own_hp": ENIGMA_REPORT_UNDERDOG_MIN_HP, "nat_w": ENIGMA_REPORT_W_DECEPTIVE_NAT}


def _ud_entry(gtp, lead_after, e, own_hp, e_fooled=4.0, find=0.1, loss=3.0):
    return {"gtp": gtp, "lead_after": lead_after, "e": e, "e_fooled": e_fooled, "find": find, "loss": loss,
            "own_hp": own_hp}


def _ud_pick(entries, **kw):
    # 最善手 E 0.2・帯 [−2, 0)・引っかかった後のリード >= 1・天井 8
    return enigma9_underdog_pick(entries, 0.2, 2.0, 0.0, 1.0, 8.0, **kw)


class TestUnderdogNaturalness:
    def test_constants(self):
        assert ENIGMA_REPORT_UNDERDOG_MIN_HP == 0.01
        assert ENIGMA_REPORT_W_DECEPTIVE_NAT == 0.45 and ENIGMA_REPORT_NAT_HP_REF == 0.20

    def test_floor_drops_moves_the_nine_dan_almost_never_plays(self):
        # 13ud50 の 202253@49 の型: K7（hp 0.4%）しか資格が無い手番は打たない＝序盤の劣勢へ回る
        rare = _ud_entry("K7", -0.27, 3.45, 0.004)
        assert _ud_pick([rare])[0]["gtp"] == "K7"  # 既定（束 OFF）は従来どおり
        assert _ud_pick([rare], **_UD_REPORT_KW) == (None, [])
        assert _ud_pick([_ud_entry("K7", -0.27, 3.45, 0.01)], **_UD_REPORT_KW)[0]["gtp"] == "K7"  # 下限は inclusive

    def test_floor_moves_the_pick_to_the_natural_twin(self):
        # 235424@34 の型: D9（hp 0.2%）と B5（hp 2.1%）はほぼ同じ罠。D9 の u を少し上にしても B5 が選ばれる
        d9 = _ud_entry("D9", -1.0, 2.0, 0.002)
        b5 = _ud_entry("B5", -1.06, 1.97, 0.021)
        assert _ud_pick([d9, b5])[0]["gtp"] == "D9"
        p, quals = _ud_pick([d9, b5], **_UD_REPORT_KW)
        assert p["gtp"] == "B5" and [c["gtp"] for c in quals] == ["B5"]

    def test_natural_bonus_breaks_close_traps_but_not_large_gaps(self):
        rare = _ud_entry("A1", -0.5, 2.0, 0.012)  # u 1.5・加点 0.027
        natural = _ud_entry("B2", -0.7, 2.0, 0.20)  # u 1.3・加点 0.45（満額）
        assert _ud_pick([rare, natural])[0]["gtp"] == "A1"
        assert _ud_pick([rare, natural], **_UD_REPORT_KW)[0]["gtp"] == "B2"
        big = _ud_entry("C3", -0.5, 2.5, 0.012)  # u 2.0＝自然さの加点 0.45 では覆らない
        assert _ud_pick([big, natural], **_UD_REPORT_KW)[0]["gtp"] == "C3"
        # 返す dict は従来どおり u・fooled_lead を持つ（加点は順位にだけ使う）
        p = _ud_pick([natural], **_UD_REPORT_KW)[0]
        assert p["u"] == pytest.approx(1.3) and p["fooled_lead"] == pytest.approx(3.3)

    def test_zero_options_are_bit_identical(self):
        rng = random.Random(20261221)
        for _ in range(300):
            entries = [
                _ud_entry(f"T{i}", rng.uniform(-2.5, 0.5), rng.uniform(0.0, 4.0), rng.choice([0.0, 0.003, 0.02, 0.3]),
                          e_fooled=rng.uniform(0.0, 6.0), find=rng.uniform(0.0, 0.4), loss=rng.uniform(0.5, 9.0))
                for i in range(rng.randint(0, 6))
            ]
            assert _ud_pick(entries, min_own_hp=0.0, nat_w=0.0) == _ud_pick(entries)

    def test_probe_picks_skip_rare_moves_only_with_the_floor(self):
        cands = [{"gtp": g, "loss": loss, "visits": 1} for g, loss in
                 (("A1", 1.5), ("B2", 2.0), ("C3", 2.5), ("E5", 3.0))]
        hp = {"A1": 0.002, "B2": 0.05, "C3": 0.009, "E5": 0.01}
        plain = enigma9_underdog_probe_picks(cands, "D4", set(), 1.0, 3.0, 6)
        assert [c["gtp"] for c in plain] == ["A1", "B2", "C3", "E5"]
        assert enigma9_underdog_probe_picks(cands, "D4", set(), 1.0, 3.0, 6, hp_of=hp.get, min_hp=0.0) == plain
        floored = enigma9_underdog_probe_picks(cands, "D4", set(), 1.0, 3.0, 6, hp_of=hp.get,
                                               min_hp=ENIGMA_REPORT_UNDERDOG_MIN_HP)
        assert [c["gtp"] for c in floored] == ["B2", "E5"]


class TestUnderdogNaturalnessEndToEnd:
    def test_natural_enough_trap_is_still_played_and_logged_with_own_hp(self):
        s, logs = _deferred_strategy(_UD_ON)  # G7 の親 humanSL は 5%
        assert s.generate_move()[0].gtp() == "G7"
        assert any("Underdog: played G7" in m and "own_hp=0.050" in m for m in logs)

    def test_rare_trap_is_neither_probed_nor_played(self):
        hp = {"D4": 0.60, "K10": 0.20, "H8": 0.10, "G7": 0.005}
        s, logs = _deferred_strategy(_UD_ON, parent_hp=hp)
        move, _thoughts = s.generate_move()
        assert move.gtp() != "G7"
        assert any("Underdog: window" in m and "probes +0" in m for m in logs)
        assert not any("Underdog: played" in m for m in logs)
        assert "G7" not in [g for batch in s.probed for g in batch]

    def test_report_off_keeps_the_rare_trap(self):
        # 束 OFF（劣勢演出の罠だけ ON の難解13路）は親 humanSL を見ない＝従来どおり G7
        s, logs = _UD._underdog_strategy(_UD.Enigma13Strategy, "enigma13", {"enigma13_underdog_until_move": 50})
        assert s.generate_move()[0].gtp() == "G7"
        assert any("Underdog: played G7" in m for m in logs)


# ---- 第2世代 Task 4: 先読みの呼び忘れ（3 か所）と wave2 の親 humanSL・注入 9段候補の温め ----
import katrain.core.ai as _ai_mod  # noqa: E402
from katrain.core.ai import (  # noqa: E402
    ENIGMA9_CHILD_VISITS,
    ENIGMA9_HP_CHILD_VISITS,
    ENIGMA9_HUMAN_PROFILE,
    ENIGMA_REPORT_INJECT_TOP_K,
    Enigma9Strategy,
)
from katrain.core.constants import PRIORITY_ENIGMA_PONDER  # noqa: E402

_E9 = _load_test_module("test_ai_enigma9.py", "_e9_helpers_task4")


def _record_ponder(s):
    calls = []
    s._start_ponder = lambda gtp, probe, player: calls.append((gtp, probe, player))
    return calls


class TestPonderCalls:
    @pytest.mark.parametrize("report", [False, True])
    def test_opening_deficit_move_ponders_its_pick(self, monkeypatch, report):
        settings = {**_OD.ON, _P19 + "target_accuracy": 50} if report else _OD.ON
        s, _logs, _q = _OD.make(monkeypatch, settings, table=_HARD_TABLE)
        calls = _record_ponder(s)
        move, _reason = s._opening_deficit_move("W")
        assert move.gtp() == ("C3" if report else "D4")
        # 打つ手の子局面（clean + hp）を渡す。束 OFF でもその手番のキャッシュに残す（差し替えの先読みが使う）
        assert calls == [(move.gtp(), s._turn_probe_cache[move.gtp()], "W")]

    def test_opening_fast_window_keeps_the_backfill_idle_time(self, monkeypatch):
        s, _logs, _q = _OD.make(monkeypatch, _OD.ON, table=_HARD_TABLE)
        calls = _record_ponder(s)
        s._opening_fast = lambda: True
        assert s._opening_deficit_move("W")[0].gtp() == "D4"
        assert calls == []

    def _swap(self, monkeypatch, fast=False):
        s, logs, _q = _OD.make(monkeypatch, {_P19 + "opening_humanstyle_moves": 0, **_OD.ON}, lead=20.0, table=_OD.TRAPS)
        calls = _record_ponder(s)
        if fast:
            s._opening_fast = lambda: True
        return s, s.generate_move()[0].gtp(), logs, calls

    def test_deficit_swap_ponders_from_the_turn_cache(self, monkeypatch):
        s, move, logs, calls = self._swap(monkeypatch)
        assert move == "D4" and any("Deficit swap: played D4" in m for m in logs)
        assert calls == [("D4", s._turn_probe_cache["D4"], "W")]
        assert self._swap(monkeypatch, fast=True)[3] == []

    def test_deficit_swap_direct_call_without_a_cache_is_safe(self, monkeypatch):
        s, _move, _logs, calls = self._swap(monkeypatch)
        delattr(s, "_turn_probe_cache")
        move, _reason = s._deficit_swap("Q16", "W")
        assert move.gtp() == "D4" and calls[-1] == ("D4", None, "W")  # probe 無し＝_start_ponder は何もしない

    def test_opening_natural_move_ponders(self, monkeypatch):
        for fast in (False, True):
            s, logs, _q = _OD.make(monkeypatch, {_P19 + "opening_natural_loss": 1.5})
            s.cn.candidate_moves = [
                {"move": "Q16", "pointsLost": 0.0, "relativePointsLost": 0.0, "visits": 500, "winrate": 0.5},
                {"move": "D4", "pointsLost": 0.3, "relativePointsLost": 0.3, "visits": 100, "winrate": 0.48},
            ]
            calls = _record_ponder(s)
            s._opening_fast = lambda f=fast: f
            move, _reason = s._opening_natural_move(Move.from_gtp("Q16", player="W"), "W")
            assert move.gtp() == "D4", logs
            if fast:
                assert calls == []
            else:
                assert len(calls) == 1 and calls[0][0] == "D4" and calls[0][2] == "W"
                assert calls[0][1]["clean"]["tag"] == "D4"


class _RecEngine:
    def __init__(self):
        self.requests = []

    def request_analysis(self, node, callback=None, error_callback=None, **kwargs):
        self.requests.append({"node": node, "callback": callback, "error_callback": error_callback, **kwargs})

    def terminate_queries(self, only_for_node=None, lock=True):
        return None

    def check_alive(self, exception_if_dead=False):
        return True


class _RecLanes:
    """PonderLanes の代わり: ジョブを手で 1 本ずつ流し、ジョブごとに done() の回数を数える。"""

    last = None

    def __init__(self, jobs, lanes, start, cancelled):
        self.jobs, self.start, self.cancelled = list(jobs), start, cancelled
        self.done_counts = {}
        _RecLanes.last = self

    def run(self):
        return None

    def launch(self, job):
        self.done_counts[job] = 0

        def done():
            self.done_counts[job] += 1

        self.start(job, done)


class _ReportPonder(Enigma9Strategy):
    def _report_lowering_active(self):
        return True


_W2 = ("wave2", "E4")
_W2_BASE = ["D5", "F4", "C4", "G5", "E3", "D3", "F6", "C6"]  # _ROOT_ANALYSIS の visits 上位 8 手
_CHILD_HP = {"D5": 0.30, "G3": 0.20, "B5": 0.10, "A1": 0.06, "J9": 0.05, "H2": 0.04}


def _wave2(monkeypatch, report=True, root_analysis=None, cancel_first=False):
    monkeypatch.setattr(_ai_mod, "PonderLanes", _RecLanes)
    game, _engine = _E9._ponder_game()
    engine = _RecEngine()
    game.engines = {"B": engine, "W": engine}
    s = (_ReportPonder if report else Enigma9Strategy)(game, {})
    probe = {
        "clean": {"moveInfos": [{"move": "D5", "visits": 50}]},
        "hp": {"humanPolicy": _E9._hp_array(9, _E9._REPLY_HP)},
    }
    s._ponder_worker(game.current_node, "E5", probe, "B", 0)
    lanes = _RecLanes.last
    lanes.launch(("root", "E4"))
    engine.requests[-1]["callback"](_E9._ROOT_ANALYSIS if root_analysis is None else root_analysis, False)
    if cancel_first:
        game._enigma_ponder_gen = 1
    n_before = len(engine.requests)
    lanes.launch(_W2)
    return game, engine, lanes, engine.requests[n_before:]


def _probes(requests):
    return [r for r in requests if "next_move" in r]


class TestPonderWave2Report:
    def test_parent_hp_is_warmed_first_under_the_real_query_conditions(self, monkeypatch):
        _game, _engine, lanes, new = _wave2(monkeypatch)
        assert len(new) == 1 and "next_move" not in new[0]
        hp = new[0]
        assert hp["node"].move.gtp() == "E4" and hp["node"].parent.move.gtp() == "E5"
        assert hp["include_policy"] is True and hp["ownership"] is False and hp["visits"] == ENIGMA9_HP_CHILD_VISITS
        assert hp["extra_settings"] == {"humanSLProfile": ENIGMA9_HUMAN_PROFILE, "ignorePreRootHistory": False}
        assert hp["priority"] == PRIORITY_ENIGMA_PONDER
        assert lanes.done_counts[_W2] == 0  # 親 humanSL が返るまでレーンを持つ

    def test_injected_nine_dan_candidates_join_and_done_fires_exactly_once(self, monkeypatch):
        _game, engine, lanes, new = _wave2(monkeypatch)
        hp = new[0]
        hp["callback"]({"humanPolicy": _E9._hp_array(9, _CHILD_HP)}, False)
        probes = _probes(engine.requests)
        injected = ["G3", "B5", "A1", "J9"]  # hp >= 0.05 の上位 4 手（D5 は既に対象・H2 は 0.04）
        assert ENIGMA_REPORT_INJECT_TOP_K == 4
        assert [r["next_move"].gtp() for r in probes[0::2]] == _W2_BASE + injected
        clean, hpq = probes[0], probes[1]
        assert clean["visits"] == ENIGMA9_CHILD_VISITS and clean["include_policy"] is False
        assert clean["extra_settings"] == {"ignorePreRootHistory": False}
        assert hpq["visits"] == ENIGMA9_HP_CHILD_VISITS and hpq["include_policy"] is True
        assert all(r["node"] is hp["node"] and r["priority"] == PRIORITY_ENIGMA_PONDER for r in probes)
        # 親 humanSL の二重の返り（callback の後の error_callback など）は無視する
        hp["callback"]({"humanPolicy": _E9._hp_array(9, _CHILD_HP)}, False)
        hp["error_callback"]({"error": "late"})
        assert len(_probes(engine.requests)) == len(probes)
        for i, r in enumerate(probes):
            assert lanes.done_counts[_W2] == 0
            r["callback"]({}, True)  # 途中経過は数えない
            if i % 3 == 0:
                r["error_callback"]({"error": "x"})
            else:
                r["callback"]({}, False)
        assert lanes.done_counts[_W2] == 1

    def test_partial_parent_hp_is_ignored(self, monkeypatch):
        _game, engine, lanes, new = _wave2(monkeypatch)
        new[0]["callback"]({"humanPolicy": _E9._hp_array(9, _CHILD_HP)}, True)
        assert _probes(engine.requests) == [] and lanes.done_counts[_W2] == 0
        new[0]["callback"]({"humanPolicy": _E9._hp_array(9, _CHILD_HP)}, False)
        assert len(_probes(engine.requests)) == 2 * (len(_W2_BASE) + 4)

    @pytest.mark.parametrize("how", ["error", "none", "empty", "no_policy"])
    def test_parent_hp_failure_falls_back_to_the_base_targets(self, monkeypatch, how):
        _game, engine, lanes, new = _wave2(monkeypatch)
        hp = new[0]
        if how == "error":
            hp["error_callback"]({"error": "boom"})
        else:
            hp["callback"]({"none": None, "empty": {}, "no_policy": {"humanPolicy": None}}[how], False)
        probes = _probes(engine.requests)
        assert [r["next_move"].gtp() for r in probes[0::2]] == _W2_BASE
        for r in probes:
            r["callback"]({}, False)
        assert lanes.done_counts[_W2] == 1

    def test_cancel_while_the_parent_hp_is_in_flight_releases_the_lane_once(self, monkeypatch):
        game, engine, lanes, new = _wave2(monkeypatch)
        game._enigma_ponder_gen = 1  # 相手が着手した
        new[0]["callback"]({"humanPolicy": _E9._hp_array(9, _CHILD_HP)}, False)
        new[0]["error_callback"]({"error": "terminated"})
        assert _probes(engine.requests) == [] and lanes.done_counts[_W2] == 1

    def test_cancel_before_the_wave_issues_nothing(self, monkeypatch):
        _game, _engine, lanes, new = _wave2(monkeypatch, cancel_first=True)
        assert new == [] and lanes.done_counts[_W2] == 1

    def test_nothing_to_warm_finishes_once(self, monkeypatch):
        _game, engine, lanes, new = _wave2(monkeypatch, root_analysis={"moveInfos": [], "rootInfo": {}})
        assert len(new) == 1  # 対象が空でも親 humanSL は温める（注入候補が出るかもしれない）
        new[0]["callback"]({}, False)
        assert _probes(engine.requests) == [] and lanes.done_counts[_W2] == 1

    def test_report_off_wave2_is_unchanged(self, monkeypatch):
        _game, engine, lanes, new = _wave2(monkeypatch, report=False)
        assert all("next_move" in r for r in new)  # 親 humanSL は撃たない
        assert [r["next_move"].gtp() for r in new[0::2]] == _W2_BASE
        for r in new:
            r["callback"]({}, False)
        assert lanes.done_counts[_W2] == 1


class TestPonderWave2ReportRealLanes:
    """本物の PonderLanes で、束 ON の wave2（親 humanSL を挟む）の後ろの own ジョブまで届く＝レーンが漏れない。"""

    @staticmethod
    def _drain(engine, game, child_hp):
        seen = 0
        while seen < len(engine.requests):
            r = engine.requests[seen]
            seen += 1
            if r["node"] is game.current_node:
                continue  # 本譜ノードの解析（own）は返さなくてよい
            if "next_move" in r:
                r["callback"]({"moveInfos": [], "humanPolicy": []}, False)
            elif r.get("include_policy"):
                r["callback"](child_hp, False)  # 親 humanSL
            else:
                r["callback"](_E9._ROOT_ANALYSIS, False)

    @pytest.mark.parametrize("child_hp", [{"humanPolicy": _E9._hp_array(9, _CHILD_HP)}, {}])
    def test_own_node_full_analysis_is_still_issued_last(self, child_hp):
        game, engine = _E9._ponder_game(watch=True)
        s = _ReportPonder(game, {})
        probe = {
            "clean": {"moveInfos": [{"move": "D5", "visits": 50}]},
            "hp": {"humanPolicy": _E9._hp_array(9, _E9._REPLY_HP)},
        }
        s._ponder_worker(game.current_node, "E5", probe, "B", 0)
        played = game.play(Move.from_gtp("E5", player="B"))
        self._drain(engine, game, child_hp)
        parents = [r for r in engine.requests if "next_move" not in r and r.get("include_policy")]
        assert len(parents) == 2  # wave2 の 2 手（ENIGMA9_PONDER_WAVE2）だけ親 humanSL を温める
        own = [r for r in engine.requests if r["node"] is played]
        assert len(own) == 1 and own[0] is engine.requests[-1]


# ---- 第3世代 Task A（spec 2026-12-21-enigma-plus-v3-competitive-lowering-design.md §4.2・§4.3）----
import katrain.core.ai as _ai_v3  # noqa: E402


def _v3_game():
    return types.SimpleNamespace(current_node=None, katrain=types.SimpleNamespace(log=lambda *a, **k: None))


class TestV3SurplusQuietNatural:
    """分岐 (1b): 大罠の無い手番でも、余剰リードの範囲で受けにくい自然な手へ外す。"""

    BEST = _entry("BEST", 0.0, 0.2, 0.30, 0.40, lead_after=30.0)
    KW = dict(lead=30.0, surplus_max_loss=12.0, forced_hp_guard=0.9, need_acc_drop=True, cap=3.0)

    def _pick(self, *alts, **kw):
        c = enigma_report_fallback_pick([self.BEST, *alts], "BEST", **{**self.KW, **kw})
        return c and c["gtp"]

    def test_quiet_natural_move_within_surplus_qualifies(self):
        # 損 5 目（cap 3 の外・余剰の上限 12 の内）・E 0.1・find 0.40・hp 6%: 旧版はどの分岐にも入らない
        assert self._pick(_entry("Q", 5.0, 0.1, 0.40, 0.06, lead_after=25.0)) == "Q"

    def test_hp_and_find_limits(self):
        assert self._pick(_entry("Q", 5.0, 0.1, 0.40, 0.03, lead_after=25.0)) is None  # hp 3% < 4%・find > 0.25
        assert self._pick(_entry("Q", 5.0, 0.1, 0.20, 0.03, lead_after=25.0)) == "Q"  # find <= 0.25 なら 2.5% まで
        assert self._pick(_entry("Q", 5.0, 0.1, 0.20, 0.02, lead_after=25.0)) is None
        assert self._pick(_entry("Q", 5.0, 0.1, 0.48, 0.30, lead_after=25.0)) is None  # find 0.48 > 0.45

    def test_needs_surplus_and_reserve(self):
        q = _entry("Q", 5.0, 0.1, 0.40, 0.06, lead_after=25.0)
        assert self._pick(q, surplus_max_loss=0.0) is None  # 余剰リードの罠 OFF
        assert self._pick(_entry("Q", 5.0, 0.1, 0.40, 0.06, lead_after=9.0)) is None  # 残りリード < 確保ライン 10
        assert self._pick(_entry("Q", 13.0, 0.1, 0.40, 0.06, lead_after=17.0)) is None  # 余剰の上限 12 の外

    def test_trap_keeping_still_applies(self):
        best_trap = _entry("BEST", 0.0, 3.0, 0.10, 0.40, lead_after=30.0)
        weak = _entry("W", 5.0, 0.5, 0.20, 0.30, lead_after=25.0)  # 最善手の罠を壊す（0.5 < 0.7 × 3.0）
        assert enigma_report_fallback_pick([best_trap, weak], "BEST", **self.KW) is None

    def test_best_find_relaxes_the_find_cap_up_to_half(self):
        best_easy = _entry("BEST", 0.0, 0.2, 0.50, 0.40, lead_after=30.0)
        q = _entry("Q", 5.0, 0.1, 0.48, 0.30, lead_after=25.0)
        assert enigma_report_fallback_pick([best_easy, q], "BEST", **self.KW)["gtp"] == "Q"

    def test_semi_forced_band_uses_the_tighter_find_cap(self):
        best_80 = _entry("BEST", 0.0, 0.2, 0.30, 0.80, lead_after=30.0)
        ok = _entry("OK", 5.0, 0.1, 0.40, 0.05, lead_after=25.0)
        loose = _entry("LOOSE", 5.0, 0.1, 0.43, 0.05, lead_after=25.0)
        assert enigma_report_fallback_pick([best_80, ok], "BEST", **self.KW)["gtp"] == "OK"
        assert enigma_report_fallback_pick([best_80, loose], "BEST", **self.KW) is None


class TestV3YoseLowTarget:
    def test_yose_target_drops_to_one_point_while_accuracy_is_above_target(self):
        best = _entry("BEST", 0.0, 0.2, 0.30, 0.40, lead_after=4.0)
        small = _entry("S", 1.0, 0.1, 0.30, 0.30, lead_after=1.2)  # (4) の小損スワップ・着手後リード 1.2
        kw = dict(lead=4.0, target=2.0, in_yose=True, forced_hp_guard=0.9, cap=3.0)
        assert enigma_report_fallback_pick([best, small], "BEST", need_acc_drop=True, **kw)["gtp"] == "S"
        assert enigma_report_fallback_pick([best, small], "BEST", need_acc_drop=False, **kw) is None
        assert enigma_report_fallback_pick([best, small], "BEST", need_acc_drop=True, aim_jigo=True, **kw) is None
        below = _entry("S", 1.0, 0.1, 0.30, 0.30, lead_after=0.8)
        assert enigma_report_fallback_pick([best, below], "BEST", need_acc_drop=True, **kw) is None


class TestV3LowReserve:
    def test_effective_reserve_drops_only_while_accuracy_is_above_target(self):
        for cls, normal, low in ((Enigma13PlusStrategy, 6.0, 1.5), (Enigma19PlusStrategy, 10.0, 2.5)):
            p = cls.KEY_PREFIX
            on = cls(_v3_game(), {f"{p}_target_accuracy": 50})
            assert on._effective_surplus_reserve(True, False) == low
            assert on._effective_surplus_reserve(False, False) == normal
            assert on._effective_surplus_reserve(True, True) == normal  # 持碁狙いは従来の確保ライン
            off = cls(_v3_game(), {})
            assert off._effective_surplus_reserve(True, False) == normal  # 束 OFF はビット同一
        for cls in (Enigma9PlusStrategy, Enigma19Strategy):
            assert cls(_v3_game(), {})._effective_surplus_reserve(True, False) == ENIGMA_REPORT_SURPLUS_RESERVE

    def test_low_reserve_reaches_the_fallback_and_the_surplus_cap(self, monkeypatch):
        seen_fb, seen_cap = [], []
        real_fb, real_cap = _ai_v3.enigma_report_fallback_pick, _ai_v3.enigma_surplus_cap

        def spy_fb(*a, **k):
            seen_fb.append(k.get("surplus_reserve"))
            return real_fb(*a, **k)

        def spy_cap(*a, **k):
            seen_cap.append(a[2] if len(a) > 2 else k.get("surplus_reserve"))
            return real_cap(*a, **k)

        monkeypatch.setattr(_ai_v3, "enigma_report_fallback_pick", spy_fb)
        monkeypatch.setattr(_ai_v3, "enigma_surplus_cap", spy_cap)
        # 白番の初手＝正確度の記録なし＝need_acc_drop True
        TestV2Wiring().test_surplus_picks_routed_to_verified_all_only_and_preserve_verified_cap()
        assert seen_fb and all(r == 2.5 for r in seen_fb)
        assert seen_cap and all(r == 2.5 for r in seen_cap)


class TestV3SemiForcedRelax:
    def test_fallback_semi_band_hp_find_and_e(self):
        best_80 = _entry("BEST", 0.0, 0.2, 0.30, 0.80, lead_after=22.0)
        # 最善手が罠でない手番: E の下限なし・hp 3%（局所 2%）・find <= 0.45（(4) の小損スワップで受ける）
        alt = _entry("ALT", 1.2, 0.1, 0.40, 0.10, lead_after=20.8)
        kw = dict(lead=22.0, forced_hp_guard=0.9, cap=3.0)
        assert enigma_report_fallback_pick([best_80, alt], "BEST", **kw)["gtp"] == "ALT"
        assert enigma_report_fallback_pick(
            [best_80, _entry("ALT", 1.2, 0.1, 0.46, 0.10, lead_after=20.8)], "BEST", **kw
        ) is None
        # 最善手が罠の手番は E >= max(0.4, 0.75 × best_E)
        best_trap = _entry("BEST", 0.0, 1.0, 0.10, 0.80, lead_after=22.0)
        bridge = _entry("BR", 2.0, 0.8, 0.20, 0.12, lead_after=20.0)  # 橋渡し（E >= 0.7 × 1.0）・半強制帯 E >= 0.75
        assert enigma_report_fallback_pick([best_trap, bridge], "BEST", **kw)["gtp"] == "BR"
        low = _entry("BR", 2.0, 0.72, 0.20, 0.12, lead_after=20.0)
        assert enigma_report_fallback_pick([best_trap, low], "BEST", **kw) is None

    def test_deficit_pick_semi_band_without_a_best_trap_has_no_e_floor(self):
        best = {"gtp": "Q16", "loss": 0.0, "lead": 10.0, "own_hp": 0.80, "e": 0.2, "find": 0.30}
        calm = {"gtp": "C3", "loss": 3.0, "lead": 7.0, "own_hp": 0.20, "e": 0.1, "find": 0.40}
        pick, _ = enigma_deficit_pick([best, calm], "Q16", 25.0, semi_forced=True)
        assert pick is not None and pick["gtp"] == "C3"
        easy = {**calm, "find": 0.50}
        assert enigma_deficit_pick([best, easy], "Q16", 25.0, semi_forced=True)[0] is None
        # 最善手が罠（E 1.6）なら E >= max(0.4, 0.75 × 1.6 = 1.2)
        best_trap = {**best, "e": 1.6}
        assert enigma_deficit_pick([best_trap, {**calm, "e": 1.1}], "Q16", 25.0, semi_forced=True)[0] is None
        assert enigma_deficit_pick([best_trap, {**calm, "e": 1.3}], "Q16", 25.0, semi_forced=True)[0]["gtp"] == "C3"


class TestV3OpeningNaturalGuard:
    HP = {"Q16": 0.80, "D4": 0.15, "C3": 0.03, "K10": 0.01}

    def _run(self, monkeypatch, extra):
        s, logs, _q = _OD.make(monkeypatch, {_P19 + "opening_natural_loss": 1.5, **extra}, hp=self.HP)
        s.cn.candidate_moves = [
            {"move": "Q16", "pointsLost": 0.0, "relativePointsLost": 0.0, "visits": 500, "winrate": 0.5},
            {"move": "D4", "pointsLost": 0.3, "relativePointsLost": 0.3, "visits": 100, "winrate": 0.48},
        ]
        _record_ponder(s)
        res = s._opening_natural_move(Move.from_gtp("Q16", player="W"), "W")
        return (res[0].gtp() if res else None), logs

    def test_guard_follows_forced_hp_guard_when_report_active(self, monkeypatch):
        move, logs = self._run(monkeypatch, {})
        assert move is None and any("near-forced" in m for m in logs)  # 束 OFF は 70% の歯止めのまま
        move, logs = self._run(monkeypatch, {_P19 + "target_accuracy": 50})
        assert move is None  # 束 ON でも forced_hp_guard 既定 0.7 なら同じ
        move, logs = self._run(monkeypatch, {_P19 + "target_accuracy": 50, _P19 + "forced_hp_guard": 0.95})
        assert move == "D4", logs


class TestV3NaturalEasyFindCap:
    """束 ON の自然な手への差し替え（勝勢・中盤・ヨセ）は受けやすい手（find > max(0.5, 最善手)）へ替えない。"""

    def test_winning_natural_skips_easy_moves_only_when_report_active(self):
        w = TestV2Wiring()
        # 最善手 Q16 は罠でない（E ~0.36・find 0.10）。C3 は罠でない受けやすい手（E 0・find 0.9）
        node, fake_probe = w._winning_setup(with_keeper=False)

        def probe(gtps, player, parent_hp=False):
            res, parent = fake_probe(gtps, player, parent_hp)
            if "Q16" in res:
                res["Q16"] = _child(28.0, 0.99, 0.4, _hp_vec({"R14": 0.10, "R15": 0.90}))
            return res, parent

        logs = []
        mv, _ = w._winning_strat(node, probe, logs, report_on=False).generate_move()
        assert mv.gtp() == "C3", [m for m in logs if "Natural" in m]
        node, fake_probe = w._winning_setup(with_keeper=False)
        logs = []
        mv, _ = w._winning_strat(node, probe, logs, report_on=True).generate_move()
        assert mv.gtp() != "C3", [m for m in logs if "Natural" in m or "fallback" in m]


# ---- 第3世代 Task B（spec 2026-12-21-enigma-plus-v3-competitive-lowering-design.md §4.1）----
from katrain.core.ai import (  # noqa: E402
    ENIGMA_DEFICIT_EXTEND_LIMIT,
    ENIGMA_DEFICIT_EXTEND_STOP,
    Enigma13Strategy,
)


class TestV3DeficitHardModeHp:
    """`enigma_deficit_pick(hard_mode=True)` の hp の下限（4% / 難しい手 2.5%・E >= 0.2 × 損・損は max_loss まで）。"""

    BEST = _dentry("B", 0.0, 0.30, 0.2, 0.30)

    def _both(self, *alts, best=None, semi=False):
        ents = [best or self.BEST, *alts]
        on = enigma_deficit_pick(ents, "B", 10.0, 15.0, semi_forced=semi, hard_mode=True)
        off = enigma_deficit_pick(ents, "B", 10.0, 15.0, semi_forced=semi)
        return (on[0] and on[0]["gtp"]), (off[0] and off[0]["gtp"]), on[1]

    def test_natural_floor_is_four_percent(self):
        assert self._both(_dentry("N", 2.0, 0.06, 0.2, 0.30))[:2] == ("N", None)
        assert self._both(_dentry("N", 2.0, 0.035, 0.2, 0.30))[:2] == (None, None)

    def test_hard_moves_go_down_to_two_and_a_half_percent_and_max_loss(self):
        assert self._both(_dentry("H", 7.0, 0.03, 1.5, 0.30))[:2] == ("H", None)  # 旧: hp < 5%・損 > 6 目
        assert self._both(_dentry("H", 5.0, 0.03, 1.1, 0.30))[:2] == ("H", None)  # E >= 0.2 × 5（旧 0.3 × 5 = 1.5）
        assert self._both(_dentry("H", 5.0, 0.03, 0.9, 0.30))[:2] == (None, None)
        assert self._both(_dentry("H", 5.0, 0.02, 1.5, 0.30))[:2] == (None, None)
        on, _g = enigma_deficit_pick([self.BEST, _dentry("H", 9.0, 0.03, 2.0, 0.30)], "B", 10.0, 8.0, hard_mode=True)
        assert on is None  # 損の上限は引数の max_loss（13路 8 目）

    def test_clear_floor_when_the_best_move_is_the_nine_dan_favourite(self):
        best = _dentry("B", 0.0, 0.60, 0.2, 0.30)
        on, off, guarded = self._both(_dentry("C", 2.0, 0.05, 0.2, 0.30), best=best)
        assert (on, off) == ("C", None)  # 旧: 本命の手番は 15% 未満を外す
        on, _off, guarded = self._both(_dentry("C", 2.0, 0.035, 0.6, 0.30), best=best)
        assert on is None and [c["gtp"] for c in guarded] == ["C"]  # 4% 未満は guarded

    def test_semi_forced_band_uses_three_percent(self):
        best = _dentry("B", 0.0, 0.80, 0.2, 0.30)
        on, _off, guarded = self._both(_dentry("S", 2.0, 0.035, 0.6, 0.30), best=best, semi=True)
        assert on == "S" and guarded == []
        on, _off, guarded = self._both(_dentry("S", 2.0, 0.035, 0.6, 0.30), best=_dentry("B", 0.0, 0.60, 0.2, 0.30))
        assert on is None and [c["gtp"] for c in guarded] == ["S"]


_EXT = {
    _P19 + "opening_deficit_until_move": 50,
    _P19 + "opening_deficit_stop": 25.0,
    _P19 + "opening_deficit_limit": 25.0,
    _P19 + "target_accuracy": 50,
    _P19 + "opening_humanstyle_moves": 0,
}


# _HARD_TABLE をリード +4.5 目へずらした組（Q16 5.0・C3 3.0・D4 1.5）＝延長区間でも応じられた後のリードがプラスに残る
_EXT_TABLE = {k: (v[0] + 4.5, *v[1:]) for k, v in _HARD_TABLE.items()}


class TestV3DeficitExtension:
    """延長区間: 束 ON・ヨセ前・持碁狙いでない手番は、正確度が目標超かリードが目標差超の間、序盤の劣勢を続ける。
    仕上げパッチ（2026-12-22・spec §7.1）からブレーキはリード側＝リード +1.5 目以下で止め、応じられた後のリードは 0 以上。"""

    def test_constants(self):
        assert (ENIGMA_DEFICIT_EXTEND_STOP, ENIGMA_DEFICIT_EXTEND_LIMIT) == (-1.5, 0.0)

    def test_continues_past_the_window_while_accuracy_is_above_target(self, monkeypatch):
        s, logs, queries = _OD.make(monkeypatch, _EXT, depth=60, lead=5.0, table=_EXT_TABLE)
        assert s._opening_deficit_move("W")[0].gtp() == "C3"
        assert any("Deficit: extended past move 50 (lead 5.00, stop -1.5, limit 0.0)" in m for m in logs)

    def test_limit_and_stop_are_clamped_only_in_the_extension(self, monkeypatch):
        table = {"Q16": (3.5, 0.52, 0.2, 0.8), "C3": (-0.5, 0.30, 1.6, 0.2), "D4": (3.0, 0.45, 0.1, 0.9)}
        s, _logs, _q = _OD.make(monkeypatch, _EXT, depth=20, lead=3.5, table=table)
        assert s._opening_deficit_move("W")[0].gtp() == "C3"  # 窓の中は limit 25
        s, _logs, _q = _OD.make(monkeypatch, _EXT, depth=60, lead=3.5, table=table)
        assert s._opening_deficit_move("W") is None  # 延長区間は応じられた後のリード >= 0（C3 は −0.5 目）
        edge = {**table, "C3": (0.0, 0.30, 1.6, 0.2)}
        s, _logs, _q = _OD.make(monkeypatch, _EXT, depth=60, lead=3.5, table=edge)
        assert s._opening_deficit_move("W")[0].gtp() == "C3"  # ちょうど 0 目は打つ（境界は inclusive）
        for lead in (1.5, -2.5):
            s, logs, queries = _OD.make(monkeypatch, _EXT, depth=60, lead=lead, table=_EXT_TABLE)
            assert s._opening_deficit_move("W") is None and queries == []
            assert any(f"Deficit: hold (lead {lead:.2f})" in m for m in logs)  # 延長区間の stop はリード +1.5 目
        s, logs, queries = _OD.make(monkeypatch, _EXT, depth=60, lead=1.6, table=_EXT_TABLE)
        s._opening_deficit_move("W")
        assert queries and not any("hold" in m for m in logs)
        s, logs, queries = _OD.make(monkeypatch, _EXT, depth=20, lead=-2.5, table=_HARD_TABLE)
        s._opening_deficit_move("W")
        assert queries and not any("hold" in m for m in logs)  # 窓の中は stop 25

    def test_lead_over_target_also_extends(self, monkeypatch):
        no_acc = {**_EXT, **_NO_EXTEND}
        s, _logs, queries = _OD.make(monkeypatch, no_acc, depth=60, lead=1.8, table=_EXT_TABLE)
        assert s._opening_deficit_move("W") is None and queries == []  # 正確度の目標なし・リード 1.8 <= 目標差 2
        s, _logs, _q = _OD.make(monkeypatch, no_acc, depth=60, lead=5.0, table=_EXT_TABLE)
        assert s._opening_deficit_move("W")[0].gtp() == "C3"

    @pytest.mark.parametrize(
        "settings, endgame",
        [
            ({_P19 + "target_accuracy": 0}, False),  # 束 OFF
            ({_P19 + "aim_jigo": True}, False),      # 持碁狙い
            ({_P19 + "endgame_move": 55}, False),    # ヨセ（手数）
            ({}, True),                              # ヨセ（sticky フラグ）
        ],
    )
    def test_closed_cases_cost_no_query(self, monkeypatch, settings, endgame):
        s, _logs, queries = _OD.make(monkeypatch, {**_EXT, **settings}, depth=60, lead=5.0, table=_EXT_TABLE)
        if endgame:
            s.game._enigma19plus_endgame = True
        assert s._opening_deficit_move("W") is None and queries == []

    def test_window_extended_hook(self, monkeypatch):
        s, _logs, _q = _OD.make(monkeypatch, _EXT, depth=60)
        assert s._window_extended("W", 0.5) is True
        assert s._window_extended("W", None) is False
        base = Enigma19Strategy(_v3_game(), {})
        assert base._window_extended("W", 10.0) is False and base._accuracy_state("W") == (False, None)

    def test_accuracy_state(self):
        game = types.SimpleNamespace(
            current_node=types.SimpleNamespace(nodes_from_root=[]), katrain=types.SimpleNamespace(log=lambda *a, **k: None)
        )
        p = _P19
        assert Enigma19PlusStrategy(game, {})._accuracy_state("W") == (False, None)
        assert Enigma19PlusStrategy(game, {p + "target_accuracy": 50})._accuracy_state("W") == (True, None)
        assert Enigma19PlusStrategy(game, {p + "surplus_trap_max_loss": 12.0})._accuracy_state("W") == (True, None)
        assert Enigma19PlusStrategy(game, {p + "forced_hp_guard": 0.9})._accuracy_state("W") == (False, None)


class TestV3DeferExtension:
    def test_defer_extends_with_the_deficit_and_the_underdog_window(self, monkeypatch):
        for depth in (50, 105):  # 序盤の劣勢の窓（50）の後・劣勢演出の罠の窓（100）の後
            s, _logs, queries = _OD.make(monkeypatch, _DEFER_ON, depth=depth, lead=2.0)
            assert s._defer_opening_deficit_for_underdog("W") is True, depth
            assert queries == []
            s, _logs, _q = _OD.make(monkeypatch, {**_DEFER_ON, **_NO_EXTEND}, depth=depth, lead=2.0)
            assert s._defer_opening_deficit_for_underdog("W") is False, depth
        for lead in (1.5, -2.5):
            s, _logs, _q = _OD.make(monkeypatch, _DEFER_ON, depth=60, lead=lead)
            assert s._defer_opening_deficit_for_underdog("W") is False, lead  # 延長区間の stop はリード +1.5 目
        s, _logs, _q = _OD.make(monkeypatch, _DEFER_ON, depth=20, lead=0.5)
        assert s._defer_opening_deficit_for_underdog("W") is True  # 窓の中は従来どおり


class TestV3UnderdogExtensionEndToEnd:
    def test_underdog_trap_is_played_past_its_window(self):
        late = {**_UD_ON, _P13 + "underdog_until_move": 20, _P13 + "opening_deficit_until_move": 20}
        s, logs = _deferred_strategy(late)  # 30 手目・黒 +3 目・正確度の記録なし
        assert s.generate_move()[0].gtp() == "G7"
        assert any("Underdog: window extended past move 20 (lead 3.00)" in m for m in logs)
        assert any("Underdog: played G7" in m for m in logs)

    def test_closed_extension_keeps_the_old_window(self):
        late = {
            **_UD_ON, _P13 + "underdog_until_move": 20, _P13 + "opening_deficit_until_move": 20,
            _P13 + "target_accuracy": 0, _P13 + "forced_hp_guard": 0.9, _P13 + "target_score": 5.0,
        }
        s, logs = _deferred_strategy(late)  # 正確度の目標なし・リード 3 <= 目標差 5
        s.generate_move()
        assert not any("extended" in m for m in logs)
        assert not any("Underdog: played" in m for m in logs)

    def test_base_enigma_never_extends(self):
        s, logs = _UD._underdog_strategy(Enigma13Strategy, "enigma13", {"enigma13_underdog_until_move": 20})
        s.generate_move()
        assert not any("extended" in m or "Underdog: played" in m for m in logs)
