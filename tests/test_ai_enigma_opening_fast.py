"""難解＋19路の「序盤を速く打つ」（spec 2026-12-20-enigma-opening-fast-design.md・KataGo/Kivy 不要）。

守っていること: 既定 OFF は解析条件が従来と同じ・窓は「9段に任せる手番のうち最初の N 手」だけ・減らした通常解析は
エンジンが空いたら通常の探索数へ戻し、相手が打ったら打ち切って次の機会にやり直す。
"""

import threading
import time
import types

import pytest

import katrain.core.game as game_mod
from katrain.core.ai import (
    ENIGMA9_CHILD_VISITS,
    Enigma9PlusStrategy,
    Enigma13PlusStrategy,
    Enigma19PlusStrategy,
    Enigma19Strategy,
    HumanStyleStrategy,
)
from katrain.core.constants import (
    AI_ENIGMA_19,
    AI_ENIGMA_19_PLUS,
    AI_OPTION_VALUES,
    PLAYER_AI,
    PLAYER_HUMAN,
    PLAYING_NORMAL,
    PRIORITY_OPENING_BACKFILL,
)
from katrain.core.game import BaseGame, Game, GameNode
from katrain.core.opening_fast import (
    OPENING_FAST_CHILD_VISITS,
    OPENING_FAST_CLEAN_VISITS,
    OPENING_FAST_HP_VISITS,
    opening_fast_window,
)
from katrain.core.sgf_parser import Move

KEY = "enigma19plus_opening_fast_moves"
ON = {KEY: 10, "enigma19plus_opening_humanstyle_moves": 12}
SIZE = (19, 19)
REAL_THREAD = threading.Thread  # `threads` fixture は threading.Thread を差し替える


class TestWindow:
    def test_first_n_moves_of_the_handoff_only(self):
        assert opening_fast_window(10, 12, SIZE, 9, 0)
        assert not opening_fast_window(10, 12, SIZE, 10, 0)
        assert opening_fast_window(30, 12, SIZE, 11, 0)
        assert not opening_fast_window(30, 12, SIZE, 12, 0)  # 9段に任せない手番は罠を探すので減らさない

    def test_off_and_other_boards(self):
        for moves in (0, None, -1):
            assert not opening_fast_window(moves, 12, SIZE, 0, 0)
        assert not opening_fast_window(10, 0, SIZE, 0, 0)
        assert not opening_fast_window(10, 12, (13, 13), 0, 0)

    def test_stones_imported_as_setup_count_as_moves(self):
        assert opening_fast_window(10, 12, SIZE, 0, 1)
        assert not opening_fast_window(10, 12, SIZE, 0, 40)  # 途中から取り込んだ局


class TestSettings:
    def test_only_19plus_has_the_key_and_it_is_off_by_default(self):
        assert Enigma19PlusStrategy.SETTING_DEFAULTS["opening_fast_moves"] == 0
        assert [k for k in AI_OPTION_VALUES if k.endswith("opening_fast_moves")] == [KEY]
        for cls in (Enigma9PlusStrategy, Enigma13PlusStrategy, Enigma19Strategy):
            assert "opening_fast_moves" not in cls.SETTING_DEFAULTS
            game = types.SimpleNamespace(current_node=None, katrain=types.SimpleNamespace(log=lambda *a, **k: None))
            assert cls(game, ON)._opening_fast() is False


class Engine:
    """頼まれた解析を記録する。answer を渡すと、その場で返事をする"""

    def __init__(self, answer=None):
        self.requests, self.terminated, self.idle, self.answer = [], [], True, answer

    def request_analysis(self, node, callback=None, **kw):
        self.requests.append((node, kw))
        if self.answer is not None:
            callback(self.answer(kw), False)

    def terminate_queries(self, only_for_node=None):
        self.terminated.append(only_for_node)

    def is_idle(self):
        return self.idle

    def check_alive(self, **_kw):
        return True


def strategy_game(settings, depth, answer):
    engine = Engine(answer)
    root = GameNode(properties={"SZ": 19, "RU": "japanese", "KM": 6.5})
    node = root
    for i in range(depth):
        node = node.play(Move((i, 0), player="BW"[i % 2]))
    node.analysis.update(completed=True, root={"scoreLead": 0.0, "winrate": 0.5, "visits": 200})
    node.analysis["moves"] = {"Q16": {"move": "Q16", "order": 0, "scoreLead": 0.0, "winrate": 0.5, "visits": 200}}
    katrain = types.SimpleNamespace(log=lambda *a, **k: None)
    game = types.SimpleNamespace(
        katrain=katrain, current_node=node, board_size=SIZE, engines={"B": engine, "W": engine}, stones=[]
    )
    return Enigma19PlusStrategy(game, settings), engine


def human_answer(_kw):
    policy = [0.0] * 362
    policy[(19 - 15 - 1) * 19 + 15] = 1.0  # Q16
    return {
        "humanPolicy": policy,
        "moveInfos": [{"move": "Q16", "scoreLead": 0.0, "winrate": 0.5, "visits": 8}],
        "rootInfo": {"scoreLead": 0.0, "winrate": 0.5},
    }


class TestStrategy:
    @pytest.mark.parametrize("settings,visits", [(ON, OPENING_FAST_CHILD_VISITS), ({**ON, KEY: 0}, ENIGMA9_CHILD_VISITS)])
    def test_child_probe_visits(self, settings, visits):
        s, engine = strategy_game(settings, 4, human_answer)
        s._probe_children(["Q16"], "B")
        assert [kw["visits"] for _n, kw in engine.requests if not kw["include_policy"]] == [visits]

    def test_handoff_uses_shallow_queries_only_when_on(self):
        for settings, want in (
            (ON, [(OPENING_FAST_HP_VISITS, False), (OPENING_FAST_CLEAN_VISITS, None)]),
            ({**ON, KEY: 0}, [(None, None), (None, None)]),  # None＝config の max_visits と ownership（従来）
        ):
            s, engine = strategy_game(settings, 2, human_answer)
            assert s.generate_move()[0].gtp() == "Q16"
            assert [(kw["visits"], kw.get("ownership")) for _n, kw in engine.requests] == want

    def test_handoff_outside_the_window_keeps_full_visits(self):
        s, engine = strategy_game(ON, 10, human_answer)
        s.generate_move()
        assert {kw["visits"] for _n, kw in engine.requests} == {None}

    def test_human_style_itself_is_unchanged(self):
        s, engine = strategy_game(ON, 2, human_answer)
        HumanStyleStrategy(s.game, {"human_kyu_rank": -8, "modern_style": True}).generate_move()
        assert [(kw["visits"], kw.get("ownership")) for _n, kw in engine.requests] == [(None, None)] * 2

    def test_failed_clean_query_uses_the_normal_analysis_not_the_shallow_one(self):
        s, engine = strategy_game(ON, 2, human_answer)
        bad = {"move": "A1", "scoreLead": 50.0, "winrate": 0.9, "visits": 8}
        policy = human_answer(None)["humanPolicy"]

        def request(node, callback=None, error_callback=None, **kw):
            if kw["include_policy"]:
                callback({"humanPolicy": policy, "moveInfos": [bad]}, False)
            else:
                error_callback("boom")

        engine.request_analysis = request
        assert s.generate_move()[0].gtp() == "Q16"


def play_game(settings=ON, ai="W", subtype=AI_ENIGMA_19_PLUS, opponent=PLAYER_HUMAN, setup=None):
    """Game.play を通せる 19路の対局（エンジンは Engine・先読みと輪は OFF）"""
    info = types.SimpleNamespace
    players = {
        ai: info(player_type=PLAYER_AI, player_subtype=subtype, name=None),
        "BW".replace(ai, ""): info(player_type=opponent, player_subtype=PLAYING_NORMAL, name=None),
    }
    katrain = types.SimpleNamespace(players_info=players, log=lambda *a, **k: None, config=lambda key, default=None: settings)
    engine = Engine()
    root = GameNode(properties={"SZ": 19, "RU": "japanese", "KM": 6.5, **(setup or {})})
    game = Game(katrain, engine, move_tree=root)
    katrain.game = game
    return game, engine


@pytest.fixture
def threads(monkeypatch):
    """スレッドを起動せず、起動しようとした処理だけ覚える"""
    started = []

    def fake(target=None, args=(), daemon=None):
        return types.SimpleNamespace(start=lambda: started.append((target, args)))

    monkeypatch.setattr(game_mod.threading, "Thread", fake)
    return started


def fasts(engine):
    return [bool(kw.get("analyze_fast")) for _n, kw in engine.requests]


class TestGame:
    def test_only_the_positions_where_the_ai_moves_are_shallow(self, threads):
        game, engine = play_game()
        for gtp, player in (("Q16", "B"), ("D4", "W"), ("Q4", "B"), ("D16", "W")):
            game.play(Move.from_gtp(gtp, player=player))
        assert fasts(engine) == [True, False, True, False]
        assert [n.move.gtp() for n in game._opening_fast_nodes] == ["Q16", "Q4"]

    @pytest.mark.parametrize(
        "kw", [{"settings": {**ON, KEY: 0}}, {"subtype": AI_ENIGMA_19}, {"opponent": PLAYER_AI}, {"settings": None}]
    )
    def test_other_games_are_analysed_in_full(self, threads, kw):
        game, engine = play_game(**kw)
        game.play(Move.from_gtp("Q16", player="B"))
        assert fasts(engine) == [False] and game._opening_fast_nodes == []

    def test_window_ends_by_the_move_count(self, threads):
        game, engine = play_game()
        for i in range(12):
            game.play(Move((i, 2), player="BW"[i % 2]))
        assert fasts(engine) == [True, False] * 4 + [True, False] + [False, False]

    def test_first_stone_imported_as_setup(self, threads):
        game, _engine = play_game(setup={"AB": ["pd"], "PL": "W"})
        assert game._opening_fast_nodes == [game.root]
        game, _engine = play_game(settings={**ON, KEY: 0}, setup={"AB": ["pd"], "PL": "W"})
        assert game._opening_fast_nodes == []

    def test_reply_prefetch_matches_the_shallow_query(self, threads):
        game, engine = play_game()
        game.play(Move.from_gtp("Q16", player="B"))
        node = game.play(Move.from_gtp("D4", player="W"))
        node.analysis.update(completed=True, root={"scoreLead": 0.0, "winrate": 0.5, "visits": 2500})
        node.analysis["moves"] = {"Q4": {"move": "Q4", "order": 0, "scoreLead": 0.0, "winrate": 0.5, "visits": 900}}
        engine.requests.clear()
        game._board_watch_prefetch_worker(node, 5)
        assert fasts(engine) == [True]


class TestBackfill:
    def started(self, threads, game):
        return [args for target, args in threads if target == game._opening_backfill_worker]

    def test_starts_after_the_ai_moved_not_after_the_opponent(self, threads):
        game, _engine = play_game()
        game.play(Move.from_gtp("Q16", player="B"))
        assert self.started(threads, game) == []
        node = game.play(Move.from_gtp("D4", player="W"))
        assert self.started(threads, game) == [(node,)]

    def test_also_starts_when_the_opponents_pass_ends_the_game(self, threads):
        game, _engine = play_game()
        game.play(Move.from_gtp("Q16", player="B"))
        game.play(Move(None, player="W"))
        threads.clear()
        node = game.play(Move(None, player="B"))
        assert self.started(threads, game) == [(node,)]

    def test_off_never_starts_a_thread(self, threads):
        game, _engine = play_game(settings={**ON, KEY: 0})
        game.play(Move.from_gtp("Q16", player="B"))
        game.play(Move.from_gtp("D4", player="W"))
        assert self.started(threads, game) == []

    def test_restores_the_full_visits_one_by_one(self, threads, monkeypatch):
        monkeypatch.setattr(game_mod, "OPENING_FAST_IDLE_SECONDS", 0.0)
        game, engine = play_game()
        fast = game.play(Move.from_gtp("Q16", player="B"))
        node = game.play(Move.from_gtp("D4", player="W"))
        engine.requests.clear()
        game._opening_backfill_worker(node)
        assert [(n, kw["visits"], kw["analyze_fast"], kw["priority"]) for n, kw in engine.requests] == [
            (fast, None, False, PRIORITY_OPENING_BACKFILL)
        ]
        assert game._opening_fast_nodes == [] and engine.terminated == []

    def test_opponent_move_cancels_and_keeps_the_rest_for_later(self, threads, monkeypatch):
        monkeypatch.setattr(game_mod, "OPENING_FAST_IDLE_SECONDS", 0.0)
        game, engine = play_game()
        fast = game.play(Move.from_gtp("Q16", player="B"))
        node = game.play(Move.from_gtp("D4", player="W"))
        engine.requests.clear()
        real = Engine.request_analysis

        def request(n, **kw):  # 補充を頼んだ直後に相手が打つ
            real(engine, n, **kw)
            engine.idle = False
            game.current_node = fast

        engine.request_analysis = request
        game._opening_backfill_worker(node)
        assert engine.terminated == [fast] and game._opening_fast_nodes == [fast]

    def test_does_not_start_while_the_engine_is_busy_or_after_a_new_game(self, threads):
        game, engine = play_game()
        game.play(Move.from_gtp("Q16", player="B"))
        node = game.play(Move.from_gtp("D4", player="W"))
        engine.requests.clear()
        engine.idle = False
        worker = REAL_THREAD(target=game._opening_backfill_worker, args=(node,))
        worker.start()
        time.sleep(0.1)
        assert worker.is_alive() and engine.requests == []
        game.katrain.game = object()  # 新しい対局になった
        worker.join(2)
        assert not worker.is_alive() and engine.requests == []
