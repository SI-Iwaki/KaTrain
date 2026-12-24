"""小窓の切り替え（spec 2026-12-22-compact-window-design.md）。Kivy の窓は作らず、純関数と kv / po / ソースだけを検査する"""

import ast
import os
import pathlib
import re
from types import SimpleNamespace

os.environ.setdefault("KIVY_NO_ARGS", "1")

import pytest

from katrain.core.ai import game_report
from katrain.core.base_katrain import Player
from katrain.core.constants import PLAYER_AI, PLAYER_HUMAN, PLAYING_NORMAL
from katrain.gui import compact_view
from katrain.gui.compact_view import CompactViewMixin, strategy_side
from katrain.gui.theme import Theme
from katrain.gui.widgets.compact_panel import REPORT_PHASES, REPORT_STATS, report_rows

ROOT = pathlib.Path(__file__).resolve().parent.parent
THRESHOLDS = [12, 6, 3, 1.5, 0.5, 0]
COLORS = Theme.EVAL_COLORS["theme:normal"]


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def players(black, white):
    make = lambda bw, ai: Player(bw, PLAYER_AI, ai) if ai else Player(bw, PLAYER_HUMAN, PLAYING_NORMAL)  # noqa: E731
    return {"B": make("B", black), "W": make("W", white)}


class Gui(CompactViewMixin):
    """players_info と設定だけを持つ代役。update_player の呼び出しを記録する"""

    compact_view = "report"
    compact_watching = False

    def __init__(self, black, white):
        self.players_info = players(black, white)
        self._config = {}
        self.calls = []
        self.compact_panel = SimpleNamespace(strategy=SimpleNamespace(selected=(0, "ai:enigma13plus", "")))

    def ai(self):
        return [info.player_subtype for info in self.players_info.values() if info.ai]

    def update_player(self, bw, **kwargs):
        self.calls.append(bw)
        self.players_info[bw].update(**kwargs)

    def _sync_engine_board_len(self):  # 本体は KaTrainGui（tests/test_engine_board_len.py）
        self.calls.append("engine")


@pytest.mark.parametrize(
    "black, white, side",
    [("ai:default", None, "B"), (None, "ai:default", "W"), (None, None, "W"), ("ai:default", "ai:human", "W")],
)
def test_strategy_side(black, white, side):
    assert strategy_side(players(black, white)) == side


@pytest.mark.parametrize("black, white", [("ai:default", None), (None, "ai:default"), ("ai:pro", "ai:pro")])
def test_selecting_a_strategy_leaves_exactly_one_ai(black, white):
    gui = Gui(black, white)
    gui.compact_select_strategy("ai:enigma13plus")
    assert gui.ai() == ["ai:enigma13plus"]
    assert gui._config["ui_state"]["compact"]["strategy"] == "ai:enigma13plus"


def test_without_an_ai_the_strategy_is_applied_only_when_watching_starts():
    gui = Gui(None, None)
    gui.compact_select_strategy("ai:enigma13plus")
    assert gui.ai() == []  # 読み込んだ棋譜の続きを AI が打ち始めない
    assert gui.calls == ["engine"]  # KataGo の準備だけは先に始める（監視を始めてからでは初手に間に合わない）
    gui.compact_prepare_watch()
    assert gui.ai() == ["ai:enigma13plus"]  # 監視の開始条件（片方だけ AI）を満たす


def test_starting_from_the_full_view_does_not_touch_the_players():
    gui = Gui(None, None)
    gui.compact_view = ""
    gui.compact_prepare_watch()
    assert gui.ai() == [] and gui.calls == []


def test_selecting_the_current_strategy_changes_nothing():
    gui = Gui("ai:enigma13plus", None)
    gui.compact_select_strategy("ai:enigma13plus")  # 表示を合わせたときに選択部品が出すイベント
    gui.compact_prepare_watch()
    assert gui.calls == []


def test_report_rows_match_the_report_popup():
    stats = {
        "B": {"accuracy": 80.0, "mean_ptloss": 1.0, "ai_top_move": 0.5, "ai_top5_move": 0.75},
        "W": {"accuracy": 60.0, "mean_ptloss": 2.0, "ai_top_move": 0.25, "ai_top5_move": 0.5},
    }
    histogram = [{"B": i, "W": 10 - i} for i in range(6)]
    rows = report_rows(stats, histogram, {"B": [0] * 15, "W": [0] * 45}, THRESHOLDS, COLORS)
    assert [cells["B"][0] for _t, _c, cells in rows[:4]] == ["80.0", "1.00", "50.0%", "75.0%"]
    for _title, _color, cells in rows[:4]:  # 黒がすべて上回っている（平均損失は小さい方が良い）
        assert cells["B"][3] == Theme.STAT_BETTER_COLOR and cells["W"][3] == Theme.STAT_WORSE_COLOR
    assert [title for title, _c, _cells in rows[4:]] == ["< 0.5", "≥ 0.5", "≥ 1.5", "≥ 3", "≥ 6", "≥ 12"]
    assert [cells["W"][0] for _t, _c, cells in rows[4:]] == ["10", "9", "8", "7", "6", "5"]


def test_report_rows_before_any_analysis():
    empty = [{"B": 0, "W": 0} for _ in THRESHOLDS]
    rows = report_rows({"B": {}, "W": {}}, empty, {"B": [], "W": []}, THRESHOLDS, COLORS)
    assert [cells["B"][0] for _t, _c, cells in rows] == [""] * len(REPORT_STATS) + ["0"] * len(THRESHOLDS)
    assert all(cells[bw][2] > 0 for _t, _c, cells in rows for bw in "BW")  # 棒の満量で 0 除算しない


def test_kv_hides_the_full_view_panels_in_the_small_window():
    kv = read("katrain/gui.kv")
    assert kv.count("or root.tsumego_view or root.compact_view") == 4  # 上のトグル2行・右パネル2行
    assert kv.count("root.zen > 0 or root.compact_view") == 2  # 下の操作ボタン
    assert "transition: NoTransition()" in kv and "name: 'compact'" in kv
    # 表の文字の大きさは <TableCellLabel> の規則に上書きされるので、必ずその後ろに置く
    assert kv.index("<CompactStatCell>:") > kv.index("<TableStatLabel>:") > kv.index("<TableCellLabel>:")
    # 重ね描きのボタンの色も同じ（前に置くと、起動直後は消してある種類まで明るく出る）
    assert kv.index("<CompactLayer>:") > kv.index("<SizedRectangleButton>:")
    assert kv.index("<CompactPhase>:") > kv.index("<SizedRectangleButton>:")


def test_report_tabs_use_the_same_ranges_as_the_report_popup():
    kv = read("katrain/popups.kv")
    popup = kv[kv.index("<GameReportPopup>") :]
    tabs = re.findall(r"text: i18n\._\('([^']+)'\)(?:(?!text:).)*?set_depth_filter\((.+?)\)\s*\n", popup, re.S)
    assert [(key, ast.literal_eval(value)) for key, value in tabs] == list(REPORT_PHASES)


def test_report_of_a_phase_not_reached_yet_is_empty():
    root = SimpleNamespace(children=[], nodes_from_root=[])
    game = SimpleNamespace(current_node=root, board_size=(19, 19))
    for _key, depth_filter in REPORT_PHASES:
        rows = report_rows(*game_report(game, THRESHOLDS, depth_filter), THRESHOLDS, COLORS)
        assert [cells["B"][0] for _t, _c, cells in rows] == [""] * len(REPORT_STATS) + ["0"] * len(THRESHOLDS)


def test_watch_buttons_stay_put_when_the_message_grows():
    """警告が3行に伸びるとボタンが 36px 下へ動き、終局直後の停止が空振りした（2026-12-23）"""
    kv = read("katrain/gui/widgets/compact_panel.py")
    bar = kv[kv.index("<CompactBar>:") : kv.index("<CompactPanel>:\n    katrain")]
    assert bar.index("compact_toggle_watch") < bar.index("    Label:")


def test_compact_flag_is_removed_before_kivy_parses_the_arguments():
    main = read("katrain/__main__.py")
    assert main.index('sys.argv.remove("--compact")') < main.index("from kivy")


def test_every_screen_reader_guards_against_capturing_the_small_window():
    main = read("katrain/__main__.py")
    for name in ("_board_watch_trigger", "_spectate_trigger", "_tsumego_capture_trigger"):
        body = main[main.index(f"def {name}(") :]
        guard = body.index("self.compact_guard_capture()")
        assert guard < min(i for i in (body.find("reader.read()"), body.find("capture_board_view(settings)")) if i >= 0)


@pytest.mark.parametrize("lang", ["jp", "en"])
def test_i18n_keys_exist(lang):
    po = read(f"katrain/i18n/locales/{lang}/LC_MESSAGES/katrain.po")
    source = read("katrain/gui/widgets/compact_panel.py") + read("katrain/gui.kv")
    keys = set(re.findall(r"['\"]((?:compact|menu):compact|compact:[a-z0-9-]+)['\"]", source))
    assert {"compact:start", "compact:full", "compact:top5", "menu:compact"} <= keys
    for key in keys:
        assert re.search(rf'msgid "{re.escape(key)}"\r?\nmsgstr "(.+)"', po), key


# --- 監視ボタンの反応（2026-12-23: 対局アプリを触った直後のクリックが空振りした） ---
class FakeWindow:
    def __init__(self):
        self.bound = {}

    def bind(self, **callbacks):
        assert not set(callbacks) & set(self.bound)  # 小窓に入るたびに重ねて登録しない
        self.bound.update(callbacks)


def click(gui, pos):
    touch = SimpleNamespace(pos=pos, ud={})
    return [gui._compact_skip_focus_click(None, touch) for _ in ("down", "move", "up")]


def test_first_click_after_the_game_app_reaches_the_small_window(monkeypatch):
    monkeypatch.delenv(compact_view.CLICK_THROUGH_HINT, raising=False)
    monkeypatch.setattr(compact_view, "Window", FakeWindow())
    gui = Gui("ai:default", None)
    gui.bind = lambda **_callbacks: None
    gui._compact_accept_first_click(True)
    gui._compact_accept_first_click(True)
    assert os.environ[compact_view.CLICK_THROUGH_HINT] == "1"
    gui._compact_accept_first_click(False)  # 全体表示では従来どおり
    assert compact_view.CLICK_THROUGH_HINT not in os.environ


def test_the_click_that_raises_the_window_does_not_play_a_stone(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(compact_view.time, "monotonic", lambda: now[0])
    gui = Gui("ai:default", None)
    gui.board_gui = SimpleNamespace(to_widget=lambda *pos: pos, collide_point=lambda x, y: y < 50)
    gui._compact_on_focus(None, True)
    now[0] += 0.05
    assert click(gui, (10, 10)) == [False] * 3  # レポートのページには石を打つ場所が無い
    gui.compact_view = "board"
    assert click(gui, (10, 10)) == [True] * 3  # 盤
    assert click(gui, (10, 90)) == [False] * 3  # 盤の上のボタン
    now[0] += 1
    assert click(gui, (10, 10)) == [False] * 3  # 2回目からは従来どおり打てる


def test_watch_button_asks_for_what_it_shows(monkeypatch):
    calls, now = [], [100.0]
    monkeypatch.setattr(compact_view.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(
        compact_view.threading, "Thread", lambda target, args, daemon: SimpleNamespace(start=lambda: target(*args))
    )
    gui = Gui("ai:default", None)
    gui._spectate_session = None
    gui._board_watch_trigger = calls.append
    for gui.compact_watching in (False, True):
        now[0] += 1
        gui.compact_toggle_watch()
    assert calls == ["start", "stop"]
    gui.compact_watching = False  # 止まって表示が変わった
    for _ in range(3):  # 焦って続けて押しても、また始めない
        now[0] += 0.4
        gui.compact_toggle_watch()
    assert calls == ["start", "stop"]
    now[0] += 1
    gui.compact_toggle_watch()
    assert calls == ["start", "stop", "start"]
