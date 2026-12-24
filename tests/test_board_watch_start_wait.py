"""監視の開始待ち（BoardStartWaiter・spec 追記19）: 盤が出る前に開始を押しても、盤が出たら自動で始まる"""

from types import SimpleNamespace

import pytest

from katrain.core import board_watch as bw
from katrain.core.constants import AI_TSUMEGO, PLAYER_AI, PLAYER_HUMAN, PLAYING_NORMAL
from katrain.gui.theme import Theme
from tests import test_spectate_session as session

EMPTY = [["."] * 9 for _ in range(9)]
ONE = [row[:] for row in EMPTY]
ONE[2][6] = "B"
RECT = (100, 200, 500, 600)


class Reader:
    def __init__(self, frame):
        self.frame = frame
        self.size = 9

    def read(self):
        if isinstance(self.frame, Exception):
            raise self.frame
        return [row[:] for row in self.frame[0]]

    def near_player_color(self):
        return self.frame[1]

    def board_screen_rect(self):
        return self.frame[2] if len(self.frame) > 2 else RECT


class Rig:
    def __init__(self, timeout=300.0):
        self.now, self.frame = 0.0, bw.PermanentCaptureError("no window")
        self.ready, self.status, self.timeouts = [], [], []
        self.waiter = bw.BoardStartWaiter(
            make_reader=lambda: Reader(self.frame),
            on_ready=lambda *args: self.ready.append(args),
            on_status=lambda kind, text: self.status.append((kind, text)),
            on_timeout=self.timeouts.append,
            timeout_sec=timeout,
            timeout_hint="（hint）",
            clock=lambda: self.now,
        )

    def run(self, frame, steps=1, dt=0.15):
        self.frame = frame
        for _ in range(steps):
            self.waiter.step()
            self.now += dt


def test_waits_quietly_then_starts_once_the_same_board_is_read_three_times():
    r = Rig()
    r.run(bw.PermanentCaptureError("x"), 5)
    r.run(ValueError("no board"), 5)
    assert r.status == [(bw.STATUS_WAITING, bw.START_WAIT_NO_WINDOW_TEXT), (bw.STATUS_WAITING, bw.START_WAIT_TEXT)]
    assert r.waiter.interval_ms == bw.START_WAIT_INTERVAL_MS
    r.run((EMPTY, "W"), 2)
    assert not r.ready and r.waiter.interval_ms == bw.START_WAIT_CONFIRM_MS
    r.run((EMPTY, "W"))
    waiter, reader, grid, size, color = r.ready[0]
    assert waiter is r.waiter and isinstance(reader, Reader) and (grid, size, color) == (EMPTY, 9, "W")


@pytest.mark.parametrize("other", [ValueError("flicker"), (ONE, "W"), (EMPTY, "B"), (EMPTY, "W", (100, 230, 500, 630))])
def test_a_different_reading_restarts_the_confirmation(other):
    r = Rig()
    r.run((EMPTY, "W"), 2)
    r.run(other)
    r.run((EMPTY, "W"), 2)
    assert not r.ready
    r.run((EMPTY, "W"))
    assert len(r.ready) == 1


def test_small_rect_jitter_is_the_same_board():
    r = Rig()
    r.run((EMPTY, "W"))
    r.run((EMPTY, "W", (104, 200, 504, 600)))
    r.run((EMPTY, "W"))
    assert len(r.ready) == 1


def test_waits_for_the_icon_color_but_not_forever():
    r = Rig()
    r.run((EMPTY, None), 10)  # 1.5 秒
    assert not r.ready
    r.run((EMPTY, "B"), 3)
    assert [args[4] for args in r.ready] == ["B"]
    r = Rig()
    r.run((EMPTY, None), 25)  # 木目盤アプリのように色が読めない盤
    assert r.ready[0][4] is None


def test_an_undelivered_start_is_repeated():
    r = Rig()
    r.run((EMPTY, "W"), 6)
    assert len(r.ready) == 2


def test_gives_up_after_the_timeout():
    r = Rig(timeout=300)
    r.run(ValueError("x"), 301, dt=1.0)
    assert r.timeouts == [r.waiter] and r.waiter._stopped.is_set()
    assert r.status[-1] == (bw.STATUS_IDLE, "5分間待っても盤が読めないため、待つのをやめました（hint）")
    r = Rig(timeout=0)
    r.run(ValueError("x"), 301, dt=10.0)
    assert not r.timeouts


def test_waiting_banner_has_a_color():
    assert bw.STATUS_WAITING in Theme.TSUMEGO_BOOK_BANNER_COLORS


# --- __main__ の配線（観戦のテストのスタブを使い、本物のメソッドを動かす） ---


@pytest.fixture
def h(monkeypatch):
    names = {
        "_do_board_watch_wait",
        "_do_board_watch_ready",
        "_board_watch_reject_tsumego",
        "_board_watch_idle_stopped",
    }
    monkeypatch.setattr(session, "_EXTRA", session._EXTRA | names)
    monkeypatch.setitem(session._GLOBALS, "AI_TSUMEGO", AI_TSUMEGO)
    monkeypatch.setitem(session._GLOBALS, "AI_TSUMEGO_SOLVER", "ai:tsumego_solver")
    methods = session._load_methods()
    monkeypatch.setattr(session, "METHODS", methods)
    monkeypatch.setattr(bw.BoardStartWaiter, "start", lambda self: None)
    h = session.Harness()
    h.compact_view = ""
    h.screen = ValueError("no board")
    monkeypatch.setattr(bw, "AppBoardReader", lambda title, sizes: Reader(h.screen))
    h.started = []
    h.synced = []
    h._sync_engine_board_len = lambda: h.synced.append((h._board_watch_kind, getattr(h._board_watcher, "waiting", None)))

    def start_watch(reader, grid, size, near_color=None, force_import=False):
        h.started.append((grid, size, near_color))
        if h.accept:
            h._board_watcher, h._board_watch_kind = SimpleNamespace(stop=lambda: None), "game"

    h.accept = True
    h._do_board_watch_start = start_watch
    return h


def press(h, want):
    h._board_watch_trigger(want)
    h.dispatch()


def test_start_before_the_game_waits_and_then_starts(h):
    press(h, "start")
    waiter = h._board_watcher
    assert isinstance(waiter, bw.BoardStartWaiter) and h._board_watch_kind == "waiting"
    h.screen = (EMPTY, "W")
    for _ in range(6):  # 知らせが2回たまっても開始は1回
        waiter.step()
    h.dispatch()
    assert h.started == [(EMPTY, 9, "W")] and h._board_watch_kind == "game" and waiter._stopped.is_set()


def test_stop_cancels_the_wait_even_if_the_board_was_just_found(h):
    press(h, "start")
    h.screen = (EMPTY, "W")
    for _ in range(3):
        h._board_watcher.step()
    h._board_watch_trigger("stop")
    h.dispatch()
    assert not h.started and h._board_watcher is None and h.banner[-1] == ("", "")


def test_the_engine_is_prepared_while_waiting_and_put_back_when_cancelled(h):
    press(h, "start")
    assert h.synced == [("waiting", True)]
    waiter = h._board_watcher
    press(h, "stop")
    assert h.synced[1:] == [(None, None)] and not waiter.waiting


def test_a_rejected_start_does_not_leave_the_wait_behind(h):
    h.accept = False
    press(h, "start")
    h.screen = (EMPTY, "W")
    for _ in range(3):
        h._board_watcher.step()
    h.dispatch()
    assert h.started and h._board_watcher is None


def test_timeout_clears_the_wait(h):
    press(h, "start")
    waiter = h._board_watcher
    waiter._started = waiter.clock() - 10000
    waiter.step()
    assert h._board_watcher is None and h.banner[-1][0] == bw.STATUS_IDLE


def test_settings_that_cannot_start_are_reported_before_the_game(h):
    h.update_player("B", player_type=PLAYER_HUMAN, player_subtype=PLAYING_NORMAL)
    press(h, "start")
    assert getattr(h, "_board_watcher", None) is None and h.banner[-1][0] == bw.STATUS_WARN
    h.compact_view = "report"  # 小窓は開始時に戦略を入れるので待ってよい
    h._board_watch_last_trigger = 0.0
    press(h, "start")
    assert h._board_watch_kind == "waiting"


def test_tsumego_strategy_is_rejected_before_waiting(h):
    h.update_player("B", player_type=PLAYER_AI, player_subtype=AI_TSUMEGO)
    press(h, "start")
    assert getattr(h, "_board_watcher", None) is None and "詰碁専用" in h.banner[-1][1]
