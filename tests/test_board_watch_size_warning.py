"""盤面監視で、AI の戦略が盤の路数に対応していないときの警告（spec 2026-08-18-board-watch-design.md 追記18）。

路数専用の戦略（難解・難解＋・擬態・一致率ひかえめ・一致率追随）は違う路数の盤では KataGo の最善手しか
打たず、ログに1行出るだけだった（実測 2026-12-17 game_20261217_121823: 難解＋（13路）のまま19路を監視して
約20手を最善手で打った）。監視の開始時にログへ出し、路数が合わない間はバナーの「監視中」を警告に差し替える。
"""

import ast
import os

import pytest

from katrain.core.board_watch import (
    STATUS_IDLE,
    STATUS_WARN,
    STATUS_WATCHING,
    WATCHING_TEXT,
    strategy_board_len,
    strategy_size_warning,
    watch_status_with_size_warning,
)
from katrain.core.constants import (
    AI_DEFAULT,
    AI_ENIGMA_13_PLUS,
    AI_ENIGMA_19,
    AI_ENIGMA_19_PLUS,
    AI_ENIGMA_9_PLUS,
    AI_HUMAN,
    AI_JIGO_9,
    AI_MIMIC_13,
    AI_PARITY_9,
    AI_VEIL_13,
    AI_VEIL_19,
    AI_VEIL_9,
)

_MAIN = os.path.join(os.path.dirname(__file__), "..", "katrain", "__main__.py")


# --- 戦略の路数 ---


@pytest.mark.parametrize(
    "subtype, side",
    [
        (AI_ENIGMA_9_PLUS, 9),
        (AI_ENIGMA_13_PLUS, 13),
        (AI_ENIGMA_19, 19),
        (AI_ENIGMA_19_PLUS, 19),
        (AI_MIMIC_13, 13),
        (AI_VEIL_9, 9),
        (AI_VEIL_13, 13),
        (AI_VEIL_19, 19),
        (AI_PARITY_9, 9),  # クラスに BOARD_LEN が無く、ゲート1で 9 を直書きしている
    ],
)
def test_size_specific_strategies_report_their_board_size(subtype, side):
    assert strategy_board_len(subtype) == side


@pytest.mark.parametrize("subtype", [AI_DEFAULT, AI_HUMAN, AI_JIGO_9, "ai:no-such-strategy", None])
def test_strategies_that_run_on_any_board_have_no_board_size(subtype):
    # 持碁（9路）は 9 路向けの調整だが、ほかの路数でも持碁の手を選ぶ（最善手に倒れない）＝警告の対象外
    assert strategy_board_len(subtype) is None


def test_every_registered_strategy_with_a_board_size_is_covered():
    from katrain.core.ai import STRATEGY_REGISTRY

    sized = {name: cls.BOARD_LEN for name, cls in STRATEGY_REGISTRY.items() if getattr(cls, "BOARD_LEN", None)}
    assert sized  # 難解・難解＋・擬態・一致率ひかえめ
    assert {name: strategy_board_len(name) for name in sized} == sized


# --- 警告文とバナー ---


def test_the_case_seen_in_a_real_game_warns():
    # game_20261217_121823: 難解＋（13路）のまま 19 路の盤を監視した
    warning = strategy_size_warning("難解＋（13路）", strategy_board_len(AI_ENIGMA_13_PLUS), 19)
    assert warning is not None
    assert "難解＋（13路）" in warning and "13路専用" in warning and "19路" in warning


@pytest.mark.parametrize(
    "subtype, size", [(AI_ENIGMA_19_PLUS, 19), (AI_VEIL_19, 19), (AI_ENIGMA_13_PLUS, 13), (AI_HUMAN, 19)]
)
def test_matching_or_unsized_strategies_do_not_warn(subtype, size):
    assert strategy_size_warning("x", strategy_board_len(subtype), size) is None


def test_unknown_board_size_does_not_warn():
    assert strategy_size_warning("x", 13, None) is None


def test_watching_banner_becomes_the_warning_while_the_size_does_not_match():
    warning = strategy_size_warning("難解＋（13路）", 13, 19)
    assert watch_status_with_size_warning(STATUS_WATCHING, WATCHING_TEXT, warning) == (STATUS_WARN, warning)


def test_watching_banner_is_unchanged_without_a_warning():
    assert watch_status_with_size_warning(STATUS_WATCHING, WATCHING_TEXT, None) == (STATUS_WATCHING, WATCHING_TEXT)


@pytest.mark.parametrize(
    "kind, text", [(STATUS_WARN, "盤面を認識できません: x"), (STATUS_IDLE, "停止しました"), ("", "")]
)
def test_other_banners_pass_through(kind, text):
    # 盤が読めない・停滞・自動停止・バナー消去は、今起きていることの方が急ぐのでそのまま出す
    assert watch_status_with_size_warning(kind, text, "路数の警告") == (kind, text)


# --- __main__ の配線（静的検査。__main__ は Kivy 依存で import できない） ---


def _functions():
    with open(_MAIN, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    return {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}


def _callee(call):
    return call.func.id if isinstance(call.func, ast.Name) else getattr(call.func, "attr", None)


def _calls(func):
    return [n for n in ast.walk(func) if isinstance(n, ast.Call)]


def _watcher_keyword(func, name):
    watcher_calls = [c for c in _calls(func) if _callee(c) == "BoardWatcher"]
    assert watcher_calls
    values = [kw.value for kw in watcher_calls[0].keywords if kw.arg == name]
    assert values
    return values[0]


def test_game_watch_start_logs_the_warning_and_routes_the_banner_through_it():
    funcs = _functions()
    start = funcs["_do_board_watch_start"]
    assert "strategy_size_warning" in [_callee(c) for c in _calls(start)]
    on_status = _watcher_keyword(start, "on_status")
    assert isinstance(on_status, ast.Attribute) and on_status.attr == "_board_watch_game_status"
    assert "watch_status_with_size_warning" in [_callee(c) for c in _calls(funcs["_board_watch_game_status"])]


def test_tsumego_watch_banner_is_not_routed_through_the_size_warning():
    # 詰碁の戦略は路数専用ではない＝詰碁の監視には関係しない
    on_status = _watcher_keyword(_functions()["_start_tsumego_watch"], "on_status")
    assert "_board_watch_game_status" not in ast.dump(on_status)
