"""難解＋（9路・13路・19路）の黒番の初手の準備（first_move_warmup・spec 2026-12-23-enigma9-speed-design.md §12）"""

import threading
import time
from types import SimpleNamespace

import pytest

from katrain.core import first_move_warmup as fm
from katrain.core.ai import AnalysisDiscardedException
from katrain.core.constants import (
    AI_DEFAULT,
    AI_ENIGMA_9_PLUS,
    AI_ENIGMA_13_PLUS,
    AI_ENIGMA_19_PLUS,
    PRIORITY_ENIGMA_PONDER,
)

BOARDS = [(AI_ENIGMA_9_PLUS, 9), (AI_ENIGMA_13_PLUS, 13), (AI_ENIGMA_19_PLUS, 19)]


def wait_until(condition, limit=5.0):
    deadline = time.time() + limit
    while not condition():
        assert time.time() < deadline, "timeout"
        time.sleep(0.005)


class Engine:
    def __init__(self, nn_board_len=9):
        self.nn_board_len, self.query_generation, self.katago_process = nn_board_len, 0, object()
        self.idle, self.asked, self.terminated = True, [], []

    def is_idle(self):
        return self.idle

    def request_analysis(self, node, **kwargs):
        self.asked.append((node, kwargs))

    def terminate_queries(self, only_for_node=None):
        self.terminated.append(only_for_node)

    def check_alive(self, **_kwargs):
        return True


@pytest.fixture
def rig(monkeypatch):
    monkeypatch.setattr(fm, "SETTLE_SEC", 0.03)
    calls, hold = [], threading.Event()
    hold.set()

    def warm(katrain, engine, strategy, rules, komi, settings, wanted):
        calls.append((rules, komi))
        while not hold.wait(0.005):
            if not wanted():
                return False
        return wanted()

    katrain = SimpleNamespace(engine=Engine(), config=lambda key, default=None: {}, log=lambda *args: None)
    warmer = fm.FirstMoveWarmer(katrain, warm=warm)
    return SimpleNamespace(
        katrain=katrain, warmer=warmer, calls=calls, hold=hold, done=lambda: wait_until(lambda: warmer._thread is None)
    )


def test_the_same_condition_is_warmed_once_before_each_game(rig):
    for _ in range(3):
        rig.warmer.request(AI_ENIGMA_9_PLUS, "chinese", 7.0)
        rig.done()
    assert rig.calls == [("chinese", 7.0)]
    rig.katrain.engine.katago_process = object()  # 起動し直すと NN キャッシュは空
    rig.warmer.request(AI_ENIGMA_9_PLUS, "chinese", 7.0)
    rig.done()
    assert len(rig.calls) == 2
    rig.warmer.game_started()  # 次の対局の前にはまた温める
    rig.warmer.request(AI_ENIGMA_9_PLUS, "chinese", 7.0)
    rig.done()
    assert len(rig.calls) == 3


@pytest.mark.parametrize("strategy, side", BOARDS)
def test_it_waits_for_the_buffer_of_the_board_and_running_queries(rig, strategy, side):
    engine = rig.katrain.engine
    engine.nn_board_len, engine.idle = 7, False  # 別の路数用
    rig.warmer.request(strategy, "chinese", 7.0)
    time.sleep(0.1)
    engine.nn_board_len = side
    time.sleep(0.05)
    assert not rig.calls
    engine.idle = True
    rig.done()
    assert len(rig.calls) == 1


def test_a_changed_komi_replaces_the_running_warm_up(rig):
    rig.hold.clear()
    rig.warmer.request(AI_ENIGMA_9_PLUS, "chinese", 7.0)
    wait_until(lambda: rig.calls)
    rig.warmer.request(AI_ENIGMA_9_PLUS, "chinese", 6.5)
    wait_until(lambda: len(rig.calls) == 2)
    rig.hold.set()
    rig.done()
    assert rig.calls == [("chinese", 7.0), ("chinese", 6.5)] and rig.warmer._done[1][2] == 6.5


@pytest.mark.parametrize("other", [None, AI_DEFAULT])
def test_a_start_of_the_game_cancels_it(rig, other):
    rig.hold.clear()
    rig.warmer.request(AI_ENIGMA_9_PLUS, "chinese", 7.0)
    wait_until(lambda: rig.calls)
    rig.warmer.request(other, None, None)
    rig.done()
    assert rig.warmer._done is None


@pytest.mark.parametrize("strategy, side", BOARDS)
@pytest.mark.parametrize("discard", ["new game", "not wanted"])
def test_a_discarded_warm_up_leaves_no_queries_behind(discard, strategy, side):
    """本番の対局が始まったら待ち続けず、発行済みの問い合わせも打ち切る"""
    engine, wanted, result = Engine(), [True], []
    katrain = SimpleNamespace(config=lambda key, default=None: default, log=lambda *args: result.append("log"))
    args = (katrain, engine, strategy, "chinese", 7.0, {}, lambda: wanted[0])
    thread = threading.Thread(target=lambda: result.append(fm.warm_first_move(*args)), daemon=True)
    thread.start()
    wait_until(lambda: engine.asked)
    ((node, query),) = engine.asked
    assert (node.board_size, node.next_player, node.komi, node.ruleset) == ((side, side), "B", 7.0, "chinese")
    assert query["priority"] == PRIORITY_ENIGMA_PONDER
    if discard == "new game":
        engine.query_generation += 1
    else:
        wanted[0] = False
    thread.join(5)
    assert result == [False] and engine.terminated == [node]
    relay = fm._WarmEngine(engine, lambda: wanted[0])
    wanted[0] = False
    with pytest.raises(AnalysisDiscardedException):
        relay.request_analysis(node)


@pytest.mark.parametrize("strategy, side", BOARDS)
@pytest.mark.parametrize("fast_moves, fast", [(12, True), (0, False)])
def test_the_19x19_opening_is_warmed_at_the_depth_it_will_be_read(strategy, side, fast_moves, fast):
    """「序盤を速く打つ」は難解＋19路だけの設定。本番の最初の解析と同じ深さで温める"""
    engine, wanted = Engine(), [True]
    settings = {"enigma19plus_opening_fast_moves": fast_moves, "enigma19plus_opening_humanstyle_moves": 12}
    katrain = SimpleNamespace(config=lambda key, default=None: default, log=lambda *args: None)
    args = (katrain, engine, strategy, "chinese", 7.0, settings, lambda: wanted[0])
    thread = threading.Thread(target=fm.warm_first_move, args=args, daemon=True)
    thread.start()
    wait_until(lambda: engine.asked)
    wanted[0] = False
    thread.join(5)
    assert engine.asked[0][1]["analyze_fast"] == (fast and side == 19)
