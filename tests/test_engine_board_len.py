"""KataGo の NN バッファを盤の大きさに合わせる切り替え（spec 2026-12-23-enigma9-speed-design.md）。

KataGo の代わりに、同じ入出力をする小さな Python プロセスを使う（切り替えは本物のプロセスとパイプで確かめる）。
"""

import ast
import os
import sys
import time
import types

import pytest

from katrain.core.board_watch import engine_board_len
from katrain.core.constants import (
    AI_DEFAULT,
    AI_ENIGMA_9_PLUS,
    AI_ENIGMA_13_PLUS,
    AI_ENIGMA_19_PLUS,
    AI_MIMIC_13,
    AI_VEIL_13,
    OUTPUT_ERROR,
)
from katrain.core.engine import KataGoEngine
from katrain.core.game_node import GameNode
from katrain.core.sgf_parser import Move

FAKE_KATAGO = r"""
import json, re, sys, time
size = re.search(r"maxBoardXSizeForNNBuffer=(\d+)", sys.argv[-1])
size = int(size.group(1)) if size else 19
if "crash=%d;" % size in sys.argv[-2]:
    sys.exit(3)
if "slow=%d;" % size in sys.argv[-2]:
    time.sleep(60)
if sys.argv[-2] == "wait%d;" % size:
    time.sleep(0.3)
print("Started, ready to begin handling requests", file=sys.stderr, flush=True)
for line in sys.stdin:
    q = json.loads(line)
    if "action" in q:
        continue
    if q["maxVisits"] == 777:
        time.sleep(0.4)
    if max(q["boardXSize"], q["boardYSize"]) > size:
        print(json.dumps({"id": q["id"], "error": "too large"}), flush=True)
    else:
        print(json.dumps({"id": q["id"], "moveInfos": [], "rootInfo": {"visits": size}}), flush=True)
"""


@pytest.fixture
def make_engine(tmp_path):
    script = tmp_path / "fake_katago.py"
    script.write_text(FAKE_KATAGO, encoding="utf-8")
    engines = []

    def make(behaviour=""):
        logs = []
        katrain = types.SimpleNamespace(log=lambda msg, level=0: logs.append((level, msg)))
        config = {"model": "m", "config": "c", "max_visits": 10, "max_time": 5, "wide_root_noise": 0.04}
        config.update({"_enable_ownership": False, "allow_recovery": False})
        engine = KataGoEngine.__new__(KataGoEngine)
        start, KataGoEngine.start = KataGoEngine.start, lambda self: None
        try:
            engine.__init__(katrain, {**config, "altcommand": "x"})
        finally:
            KataGoEngine.start = start
        engine.shell = False
        engine.command = [sys.executable, "-u", str(script), behaviour or "-", "homeDataDir=x"]
        engine.logs, engine.spawned = logs, []
        spawn = engine._spawn
        engine._spawn = lambda command: engine.spawned.append(spawn(command)) or engine.spawned[-1]
        engine.start()
        engines.append(engine)
        return engine

    yield make
    for engine in engines:
        engine.shutdown(finish=None)
        for process in engine.spawned:
            process.kill()
            process.wait()


def wait_until(condition, limit=10.0):
    deadline = time.time() + limit
    while not condition():
        assert time.time() < deadline, "timeout"
        time.sleep(0.005)


def ask(engine, size=9, visits=None):
    """1クエリの答え。返った visits は答えたプロセスのバッファの一辺。"""
    got = []
    engine.request_analysis(
        GameNode(properties={"SZ": size, "RU": "chinese", "KM": 7.0}),
        callback=lambda a, partial: got.append(a["rootInfo"]["visits"]),
        error_callback=lambda a: got.append(a["error"]),
        visits=visits,
    )
    return got


def answer(engine, **kwargs):
    got = ask(engine, **kwargs)
    wait_until(lambda: got)
    return got[0]


class TestCommand:
    def test_the_default_board_keeps_the_command_as_is(self, make_engine):
        engine = make_engine()
        assert engine._command_for(19) is engine.command

    def test_a_small_board_only_adds_the_buffer_size_to_the_override(self, make_engine):
        engine = make_engine()
        command = engine._command_for(9)
        assert command[:-1] == engine.command[:-1]
        assert command[-1] == "homeDataDir=x,maxBoardXSizeForNNBuffer=9,maxBoardYSizeForNNBuffer=9"

    def test_a_custom_command_is_never_touched(self, make_engine):
        engine = make_engine()
        engine.shell = True
        assert engine._command_for(9) is engine.command
        engine.prefer_board_len(9)
        assert engine._standby_len is None and len(engine.spawned) == 1


class TestSwitch:
    def test_the_current_process_answers_until_the_next_one_is_ready(self, make_engine):
        engine = make_engine()
        assert answer(engine) == 19
        engine.prefer_board_len(9)
        assert answer(engine) in (19, 9)  # 準備中も待たされない
        wait_until(lambda: engine.nn_board_len == 9)
        assert answer(engine) == 9
        old, new = engine.spawned
        wait_until(lambda: old.poll() is not None)
        assert engine.katago_process is new and new.poll() is None
        assert not [m for level, m in engine.logs if level == OUTPUT_ERROR]

    def test_a_running_query_is_finished_before_the_switch(self, make_engine):
        engine = make_engine()
        assert answer(engine) == 19
        slow = [ask(engine, visits=777) for _ in range(3)]
        engine.prefer_board_len(9)
        wait_until(lambda: engine.nn_board_len == 9)
        assert slow == [[19], [19], [19]]

    def test_queries_are_never_lost_while_switching_back_and_forth(self, make_engine):
        engine = make_engine()
        answers = []
        for side in (9, None, 9):
            engine.prefer_board_len(side)
            wait_until(lambda: answers.append(ask(engine)) or time.sleep(0.01) or engine.nn_board_len == (side or 19))
        wait_until(lambda: all(answers))
        assert all(len(a) == 1 and a[0] in (9, 19) for a in answers)

    def test_asking_for_the_same_size_does_nothing(self, make_engine):
        engine = make_engine()
        engine.prefer_board_len(None)
        engine.prefer_board_len(19)
        assert len(engine.spawned) == 1
        engine.prefer_board_len(9)
        engine.prefer_board_len(9)
        wait_until(lambda: engine.nn_board_len == 9)
        engine.prefer_board_len(9)
        assert len(engine.spawned) == 2

    def test_changing_back_while_preparing_cancels_the_preparation(self, make_engine):
        engine = make_engine("slow=9;")
        engine.prefer_board_len(9)
        wait_until(lambda: engine._standby)
        engine.prefer_board_len(None)
        wait_until(lambda: engine.spawned[1].poll() is not None)
        assert engine.nn_board_len == 19 and engine._standby is None and answer(engine) == 19

    def test_a_size_that_does_not_start_keeps_the_current_process_and_is_not_retried(self, make_engine):
        engine = make_engine("crash=9;")
        engine.prefer_board_len(9)
        wait_until(lambda: engine._standby_failed == (9,))
        assert answer(engine) == 19 and engine._standby_len is None
        engine.prefer_board_len(9)
        assert len(engine.spawned) == 2
        assert [m for level, m in engine.logs if level == OUTPUT_ERROR and "9x9" in m]

    def test_shutdown_leaves_no_process_behind(self, make_engine):
        engine = make_engine("slow=9;")
        engine.prefer_board_len(9)
        wait_until(lambda: engine._standby)
        engine.shutdown(finish=False)
        for process in engine.spawned:
            wait_until(lambda: process.poll() is not None)

    def test_restart_keeps_the_size(self, make_engine):
        engine = make_engine()
        engine.prefer_board_len(9)
        wait_until(lambda: engine.nn_board_len == 9)
        engine.restart()
        assert answer(engine) == 9


class TestLargerBoard:
    def test_a_board_that_does_not_fit_brings_the_full_size_back(self, make_engine):
        engine = make_engine()
        engine.prefer_board_len(9)
        wait_until(lambda: engine.nn_board_len == 9)
        assert answer(engine, size=13) == 19  # エラーでなく 19路用のプロセスが答える
        assert engine.nn_board_len == 19 and len(engine.spawned) == 3

    def test_a_full_size_process_being_prepared_is_used_instead_of_a_new_one(self, make_engine):
        engine = make_engine()
        engine.prefer_board_len(9)
        wait_until(lambda: engine.nn_board_len == 9)
        engine.command[-2] = "wait19;"
        engine.prefer_board_len(None)
        wait_until(lambda: engine._standby)
        assert answer(engine, size=19) == 19
        assert engine.nn_board_len == 19 and len(engine.spawned) == 3 and engine._standby is None
        time.sleep(0.05)
        assert answer(engine) == 19 and engine.katago_process is engine.spawned[2]

    def test_a_smaller_process_being_prepared_is_used_when_the_board_fits(self, make_engine):
        engine = make_engine()
        engine.prefer_board_len(9)
        wait_until(lambda: engine.nn_board_len == 9)
        engine.command[-2] = "wait13;"
        engine.prefer_board_len(13)
        wait_until(lambda: engine._standby)
        first, second = ask(engine, size=13), ask(engine, size=13)
        wait_until(lambda: first and second)
        assert first == second == [13]
        assert engine.nn_board_len == 13 and len(engine.spawned) == 3 and engine._standby is None
        engine.prefer_board_len(13)  # 直後の update_player からの指示で起動し直さない
        time.sleep(0.05)
        assert len(engine.spawned) == 3 and engine.katago_process is engine.spawned[2]
        assert answer(engine, size=19) == 19 and engine.nn_board_len == 19

    def test_a_process_being_prepared_that_is_too_small_is_dropped(self, make_engine):
        engine = make_engine()
        engine.prefer_board_len(13)
        wait_until(lambda: engine.nn_board_len == 13)
        engine.command[-2] = "slow=9;"
        engine.prefer_board_len(9)
        wait_until(lambda: engine._standby)
        assert answer(engine, size=19) == 19 and engine.nn_board_len == 19
        wait_until(lambda: engine.spawned[2].poll() is not None)

    def test_a_second_thread_does_not_replace_a_process_that_already_fits(self, make_engine):
        engine = make_engine()
        engine.prefer_board_len(13)
        wait_until(lambda: engine.nn_board_len == 13)
        engine._grow_board_len(13)  # 盤の大きさを見た後、ロックを待つ間に別のスレッドが替えていた場合
        assert engine.nn_board_len == 13 and len(engine.spawned) == 2

    def test_a_board_that_fits_does_not_restart_anything(self, make_engine):
        engine = make_engine()
        assert answer(engine, size=19) == 19 and answer(engine, size=9) == 19
        assert len(engine.spawned) == 1


class TestWhichBoard:
    """どの戦略・盤のときに小さくするか（`board_watch.engine_board_len`）。"""

    @pytest.mark.parametrize(
        "subtypes, size, in_use, expected",
        [
            ([AI_ENIGMA_9_PLUS], (9, 9), False, 9),
            ([AI_ENIGMA_9_PLUS], (9, 9), True, 9),
            ([AI_ENIGMA_9_PLUS], (19, 19), False, 9),  # 起動直後の空き盤で戦略だけ選んだ状態
            ([AI_ENIGMA_9_PLUS], (19, 19), True, None),  # 人間が大きい盤で打っている
            ([AI_ENIGMA_9_PLUS, AI_ENIGMA_9_PLUS], (9, 9), True, 9),
            ([AI_ENIGMA_13_PLUS], (13, 13), True, 13),
            ([AI_MIMIC_13], (13, 13), True, 13),
            ([AI_VEIL_13], (13, 13), True, 13),
            ([AI_ENIGMA_13_PLUS], (19, 19), False, 13),
            ([AI_ENIGMA_13_PLUS], (19, 19), True, None),
            ([AI_ENIGMA_9_PLUS, AI_ENIGMA_13_PLUS], (13, 13), True, None),
            ([AI_ENIGMA_19_PLUS], (19, 19), True, None),
            ([AI_DEFAULT], (9, 9), True, None),
            ([AI_ENIGMA_9_PLUS, AI_DEFAULT], (9, 9), True, None),
            ([], (9, 9), True, None),
        ],
    )
    def test_only_9x9_and_13x13_strategies_use_a_small_buffer(self, subtypes, size, in_use, expected):
        assert engine_board_len(subtypes, size, in_use) == expected


class TestGuiWiring:
    """`__main__` は Kivy 依存で import できないので、メソッドだけ取り出して動かす。"""

    @pytest.fixture
    def sync(self):
        path = os.path.join(os.path.dirname(__file__), "..", "katrain", "__main__.py")
        with open(path, encoding="utf-8") as f:
            self.tree = ast.parse(f.read())
        self.methods = {n.name: n for n in ast.walk(self.tree) if isinstance(n, ast.FunctionDef)}
        scope = {"engine_board_len": engine_board_len}
        exec(compile(ast.Module([self.methods["_sync_engine_board_len"]], []), path, "exec"), scope)
        return scope["_sync_engine_board_len"]

    def app(self, engine, size=9, moves=(), ai=True, compact="", spectating=False, waiting=None):
        player = lambda ai: types.SimpleNamespace(ai=ai, human=not ai, player_subtype=AI_ENIGMA_9_PLUS if ai else "")
        node = GameNode(properties={"SZ": size, "RU": "chinese", "KM": 7.0})
        for color, gtp in moves:
            node = node.play(Move.from_gtp(gtp, player=color))
        game = types.SimpleNamespace(current_node=node, board_size=(size, size))
        panel = types.SimpleNamespace(strategy=types.SimpleNamespace(selected=(0, AI_ENIGMA_9_PLUS, "")))
        app = types.SimpleNamespace(
            engine=engine, game=game, players_info={"B": player(ai), "W": player(False)}, compact_view=compact,
            compact_panel=panel, _spectate_session=None, _spectate_importing=spectating,
        )
        self.warm = []
        app._first_move_warmer = types.SimpleNamespace(request=lambda *args: self.warm.append(args))
        app.config = lambda key, default=None: {"game/rules": "chinese", "game/komi": 7.0}[key]
        if waiting is not None:  # 開始待ち（False = 盤が決まって監視の開始に移った後）
            app._board_watcher, app._board_watch_kind = types.SimpleNamespace(waiting=waiting, old_game=game), "waiting"
        return app

    @pytest.mark.parametrize(
        "size, moves, compact, spectating, expected",
        [
            (19, (), "report", False, 9),  # 小窓で戦略を選んで監視の開始を待っている
            (19, (("B", "Q16"),), "report", False, None),  # 棋譜を開いている
            (19, (), "report", True, None),
            (19, (), "", False, None),
        ],
    )
    def test_the_strategy_chosen_in_the_compact_window_counts_before_watching(self, sync, size, moves, compact, spectating, expected):
        asked = []
        engine = types.SimpleNamespace(prefer_board_len=asked.append)
        sync(self.app(engine, size, moves, ai=False, compact=compact, spectating=spectating))
        assert asked == [expected]

    @pytest.mark.parametrize(
        "size, moves, expected",
        [(9, (), 9), (9, (("B", "E5"), ("W", "C3")), 9), (19, (("B", "Q16"),), 9), (19, (("B", "Q16"), ("W", "D4")), None)],
    )
    def test_the_engine_is_told_which_board_is_coming(self, sync, size, moves, expected):
        asked = []
        sync(self.app(types.SimpleNamespace(prefer_board_len=asked.append), size, moves))
        assert asked == [expected]

    PLAYED = (("B", "K10"), ("W", "D4"))

    @pytest.mark.parametrize("waiting, expected", [(True, 9), (False, 9), (None, None)])
    def test_the_finished_game_on_the_board_does_not_matter_while_waiting(self, sync, waiting, expected):
        """13路を打ち終えて 9路の戦略で待つ間に切り替える。対局の開始と同時だと初手が遅い"""
        asked = []
        sync(self.app(types.SimpleNamespace(prefer_board_len=asked.append), 13, self.PLAYED, waiting=waiting))
        assert asked == [expected]

    def test_the_imported_board_counts_even_before_the_wait_is_replaced(self, sync):
        """9路の戦略のまま、出た盤が途中の 13路だった。取り込んだ後の盤で決める"""
        asked = []
        app = self.app(types.SimpleNamespace(prefer_board_len=asked.append), 13, self.PLAYED, waiting=False)
        app._board_watcher.old_game = object()
        sync(app)
        assert asked == [None]

    @pytest.mark.parametrize(
        "options, warmed",
        [
            (dict(waiting=True), True),
            (dict(waiting=True, size=13, moves=PLAYED), True),
            (dict(waiting=False), False),  # 監視の開始に移った
            (dict(compact="report", ai=False), True),  # 小窓で監視を押す前
            (dict(compact="report", size=13, moves=PLAYED), False),  # 棋譜を開いている
            (dict(compact="report", ai=False, spectating=True), False),
            (dict(), False),  # 全体表示での普通の対局
        ],
    )
    def test_the_first_move_is_warmed_only_before_a_watched_game(self, sync, options, warmed):
        sync(self.app(types.SimpleNamespace(prefer_board_len=lambda side: None), **options))
        assert self.warm == [(AI_ENIGMA_9_PLUS if warmed else None, "chinese", 7.0)]

    def test_an_imported_larger_board_keeps_the_full_size(self, sync):
        """途中の 19路の盤を取り込んだ直後。小さくすると次の1手で 19路用に戻すことになる"""
        asked = []
        app = self.app(types.SimpleNamespace(prefer_board_len=asked.append), 19)
        app.game.current_node.set_property("AB", ["dd", "pp"])
        sync(app)
        assert asked == [None]

    def test_an_engine_without_the_feature_is_left_alone(self, sync):
        sync(self.app(object()))

    def test_it_runs_whenever_a_player_is_changed(self, sync):
        calls = [n.func.attr for n in ast.walk(self.methods["update_player"]) if isinstance(n, ast.Call) and hasattr(n.func, "attr")]
        assert "_sync_engine_board_len" in calls
