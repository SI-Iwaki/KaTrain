"""小窓のルールとコミ（spec 2026-12-22-compact-window-design.md §7）: 組み合わせの選択・0.5 目刻み・監視中の対局への反映"""

import os
from types import SimpleNamespace

os.environ.setdefault("KIVY_NO_ARGS", "1")

import pytest

from katrain.core.constants import PRIORITY_GAME_ANALYSIS
from katrain.core.game import BaseGame
from katrain.core.game_node import GameNode
from katrain.core.sgf_parser import Move
from katrain.gui import compact_view
from katrain.gui.compact_view import CompactViewMixin, rules_name, step_komi
from katrain.gui.widgets.compact_panel import RULE_PRESETS, rules_text


class Clock:
    """予約だけして、fire() で最後の1つを実行する"""

    def __init__(self):
        self.events = []

    def schedule_once(self, fn, _delay=0):
        event = SimpleNamespace(fn=fn, live=True)
        event.cancel = lambda: setattr(event, "live", False)
        self.events.append(event)
        return event

    def fire(self):
        events, self.events = [e for e in self.events if e.live], []
        for event in events:
            event.fn(0)
        return len(events)


class Engine:
    def __init__(self):
        self.calls = []

    def on_new_game(self):
        self.calls.append("discard")

    def request_analysis(self, node, priority=None, analyze_fast=False, **_kwargs):
        self.calls.append((node.depth, priority == PRIORITY_GAME_ANALYSIS, analyze_fast))


class Gui(CompactViewMixin):
    compact_view = "report"
    compact_rules, compact_komi = "chinese", 7.0
    _spectate_session = None

    def __init__(self, kind=None, rules="chinese", komi=7.0):
        self._config = {"game": {"rules": "chinese", "komi": 7.0, "size": "9"}}
        self._board_watch_kind = kind
        self.engine = Engine()
        self.saved, self.sent, self.spectate = [], [], []
        self.new_game(rules, komi)

    def new_game(self, rules, komi):
        self.game = BaseGame(self, move_tree=GameNode(properties={"SZ": 9, "RU": rules, "KM": komi}))
        self.game.engines = {"B": self.engine, "W": self.engine}

    def config(self, key, default=None):
        section, name = key.split("/")
        return self._config[section].get(name, default)

    def log(self, *_args):
        pass

    def save_config(self, key):
        self.saved.append((key, dict(self._config[key])))

    def __call__(self, message, *args):
        assert message == "compact-rules"
        self.sent.append(args)
        self._do_compact_rules(*args)

    def _do_spectate_info(self, *args):
        self.spectate.append(args)


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(compact_view, "Clock", clock)
    return clock


def test_presets():
    assert RULE_PRESETS == (("japanese", 6.5), ("chinese", 7.0), ("chinese", 7.5))


@pytest.mark.parametrize("komi, delta, want", [(7.0, 0.5, 7.5), (0.0, -0.5, -0.5), (3.75, 0.5, 4.0), (150, 0.5, 150)])
def test_komi_steps_stay_valid_for_katago(komi, delta, want):
    assert step_komi(komi, delta) == want


def test_rules_text():
    words = {"compact:chinese": "中国", "korean": "韓国"}
    assert rules_text(words.get, "chinese", 7.0) == "中国 7" and rules_text(words.get, "korean", 6.5) == "韓国 6.5"
    assert rules_text(words.get, "", 7.5) == "? 7.5"  # ルールを細かく指定した棋譜


def test_rules_name():
    assert [rules_name(r) for r in ("jp", "Chinese", '{"suicide": true}')] == ["japanese", "chinese", ""]


def test_one_click_before_the_game_saves_and_leaves_the_open_game_alone(clock):
    gui = Gui()
    gui.compact_select_rules("japanese", 6.5)
    assert gui.saved == [("game", {"rules": "japanese", "komi": 6.5, "size": "9"})]
    assert clock.fire() == 0 and gui.game.root.komi == 7.0
    gui._compact_sync_rules()
    assert (gui.compact_rules, gui.compact_komi) == ("japanese", 6.5)


def test_repeated_clicks_reach_the_watched_game_once(clock):
    gui = Gui(kind="game")
    gui.game.play(Move.from_gtp("E5", player="B"))
    for _ in range(3):
        gui.compact_step_komi(0.5)
        gui._compact_sync_rules()  # 反映を待つ間に表示が元の値へ戻らない
    assert gui.compact_komi == 8.5 and gui.engine.calls == []
    clock.fire()
    assert gui.sent == [("chinese", 8.5)] and gui.game.root.komi == 8.5
    # 古い問い合わせを捨ててから、今の局面を先に通常の読みで、残りを低い優先度の速い読みで
    assert gui.engine.calls == ["discard", (1, False, False), (0, True, True)]
    assert gui._compact_rules_pending is None


def test_same_value_does_nothing(clock):
    gui = Gui(kind="game")
    gui.compact_select_rules("chinese", 7.0)
    assert not gui.saved and clock.fire() == 0


def test_a_new_game_while_waiting_drops_the_old_request(clock):
    gui = Gui(kind="game")
    gui.compact_step_komi(0.5)
    gui.new_game("chinese", 7.5)
    clock.fire()
    assert gui.sent == [] and gui.engine.calls == []
    gui._compact_sync_rules()
    assert gui.compact_komi == 7.5


def test_spectating_changes_only_that_game(clock):
    gui = Gui()
    gui._spectate_session = {}
    gui.compact_select_rules("japanese", 6.5)
    clock.fire()
    assert gui.spectate == [("japanese", 6.5, None, None, None)]
    assert gui.saved == [] and gui._config["game"]["komi"] == 7.0


def test_starting_on_the_same_board_adopts_the_shown_values():
    gui = Gui(rules="japanese", komi=6.5)
    gui.compact_align_rules()
    assert (gui.game.root.ruleset, gui.game.root.komi) == ("chinese", 7.0)
    assert gui.engine.calls == ["discard", (0, False, False)]
    gui = Gui(rules="japanese", komi=6.5)
    gui.compact_view = ""  # 全体表示では従来どおり
    gui.compact_align_rules()
    assert gui.game.root.komi == 6.5
