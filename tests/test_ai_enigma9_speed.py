"""難解＋（9路）の先読みの始め方（spec 2026-12-23-enigma9-speed-design.md）。

先読みの結果はすべて捨てる（KataGo の NN キャッシュを温めるだけ）ので、ここで見るのは「いつ・何を・どの順に出すか」と
「自ノードの解析を遅らせない・消さない」こと。
"""

import copy
import threading
import time
import types

import pytest

import katrain.core.ai as ai_module
from katrain.core.ai import Enigma9PlusStrategy, Enigma9Strategy, Enigma13PlusStrategy, Enigma19PlusStrategy
from katrain.core.constants import AI_ENIGMA_9_PLUS, PLAYER_AI, PLAYER_HUMAN, PRIORITY_ENIGMA_PONDER
from katrain.core.game import BaseGame, Game, Move
from katrain.core.game_node import GameNode

ROOT = {
    "moveInfos": [
        {"move": g, "order": i, "visits": 50 - i, "scoreLead": 0.0, "winrate": 0.5, "pv": [g]}
        for i, g in enumerate(["D5", "F4", "C4", "G5"])
    ],
    "policy": [0.0] * 82,
    "rootInfo": {"visits": 2000, "scoreLead": 0.0, "winrate": 0.5},
}
REPLIES = {"E4": 0.30, "D4": 0.20, "E6": 0.15, "F5": 0.10, "D6": 0.05, "C3": 0.02}


def human_policy(values):
    policy = [0.0] * 82
    for gtp, value in values.items():
        x, y = Move.from_gtp(gtp).coords
        policy[(8 - y) * 9 + x] = value
    return policy


class Engine:
    query_generation = 0

    def __init__(self):
        self.requests, self.lock = [], threading.Lock()

    def request_analysis(self, node, callback=None, error_callback=None, **kwargs):
        with self.lock:
            self.requests.append({"node": node, "callback": callback, **kwargs})

    def terminate_queries(self, only_for_node=None, lock=True):
        pass

    def check_alive(self, exception_if_dead=False):
        return True


def make(watch=True, cls=Enigma9PlusStrategy, settings=None):
    """黒 AI が E5 を打つ直前の 9路の空き盤。"""
    player = lambda kind, subtype="": types.SimpleNamespace(
        ai=kind == PLAYER_AI, human=kind == PLAYER_HUMAN, player_type=kind, player_subtype=subtype
    )
    katrain = types.SimpleNamespace(
        log=lambda *a, **k: None,
        players_info={"B": player(PLAYER_AI, AI_ENIGMA_9_PLUS), "W": player(PLAYER_HUMAN)},
    )
    game = BaseGame(katrain, move_tree=GameNode(properties={"SZ": 9, "RU": "chinese", "KM": 7.0}))
    engine = Engine()
    game.engines = {"B": engine, "W": engine}
    game.board_watch_active, game.board_watch_probe_warm = watch, False
    return cls(game, settings or {}), game, engine


def kind(request, played=None):
    if request["node"] is played:
        return "own"
    if request.get("next_move"):
        return "child " + request["node"].move.gtp()
    if (request.get("extra_settings") or {}).get("humanSLProfile"):
        return "replies"
    return "root " + request["node"].move.gtp()


def wait_until(condition, limit=5.0):
    deadline = time.time() + limit
    while not condition():
        assert time.time() < deadline, "timeout"
        time.sleep(0.005)


def respond(engine, played, order, start=0, hold=()):
    """出ているクエリへ届いた順に答える（hold に入れた種類には答えない）。"""
    seen = start
    while seen < len(engine.requests):
        r = engine.requests[seen]
        seen += 1
        name = kind(r, played)
        if not r.get("next_move") or not order or order[-1] != name:
            order.append(name)
        if name in hold:
            continue
        r["callback"]({"moveInfos": [], "humanPolicy": []} if r.get("next_move") else copy.deepcopy(ROOT), False)
    return seen


PROBE = {"clean": {"moveInfos": []}, "hp": {"humanPolicy": human_policy(REPLIES)}}


class TestMoreRepliesAreWarmed:
    """相手の3〜5番手の応手の子局面も温める（従来は上位2手だけ）。自ノードの解析より後ろに置く。"""

    def run(self, watch, cls=Enigma9PlusStrategy, hold=()):
        strategy, game, engine = make(watch, cls)
        strategy._ponder_worker(game.current_node, "E5", PROBE, "B", 0)
        played = game.play(Move.from_gtp("E5", player="B"))
        order = []
        respond(engine, played, order, hold=hold)
        return order, game, engine, played

    def test_the_rest_starts_only_after_the_own_analysis_is_finished(self):
        order, game, engine, played = self.run(watch=True)
        rest = ["child E6", "child F5", "child D6"]
        assert [o for o in order if o.startswith("child")] == ["child E4", "child D4"] + rest
        assert order[order.index("own") + 1 :] == rest  # own の前に増えたクエリは無い
        held, *_ = self.run(watch=True, hold=("own",))
        assert held == order[: order.index("own") + 1]  # own が済むまで何も足さない

    def test_everything_before_the_own_analysis_is_the_same_as_the_original(self):
        plus, *_ = self.run(watch=True)
        plain, *_ = self.run(watch=True, cls=Enigma9Strategy)
        assert plain[-1] == "own" and plus[: len(plain)] == plain

    def test_without_watch_mode_the_rest_simply_follows(self):
        order, *_ = self.run(watch=False)
        assert "own" not in order
        assert [o for o in order if o.startswith("child")] == ["child " + g for g in ("E4", "D4", "E6", "F5", "D6")]

    def test_the_rest_stops_when_the_opponent_moves(self):
        strategy, game, engine = make()
        strategy._ponder_worker(game.current_node, "E5", PROBE, "B", 0)
        played = game.play(Move.from_gtp("E5", player="B"))
        respond(engine, played, [], hold=("own",))
        game._enigma_ponder_gen = 1
        own, sent = next(r for r in engine.requests if r["node"] is played), len(engine.requests)
        own["callback"](copy.deepcopy(ROOT), False)
        assert len(engine.requests) == sent

    def test_all_of_them_are_queries_that_the_next_move_can_terminate(self):
        order, game, engine, played = self.run(watch=True)
        assert all(r["priority"] == PRIORITY_ENIGMA_PONDER for r in engine.requests)
        nodes = game._enigma_ponder[1]
        assert all(any(r["node"] is n for n in nodes) for r in engine.requests)

    def test_other_board_sizes_are_unchanged(self):
        for cls in (Enigma9Strategy, Enigma13PlusStrategy, Enigma19PlusStrategy):
            assert cls.PONDER_EXTRA_WAVE2 == 0
        assert ai_module.ENIGMA9_PONDER_WAVE2 + Enigma9PlusStrategy.PONDER_EXTRA_WAVE2 == ai_module.ENIGMA9_PONDER_REPLIES


class TestMovesChosenWithoutProbes:
    """子局面を読まずに決めた手（最善手・ヨセ・9段に任せた手）の後も先読みする。自ノードの解析が先。"""

    def start(self):
        strategy, game, engine = make()
        before = set(threading.enumerate())
        strategy._start_ponder("E5", None, "B", own_first=True)
        self.workers = set(threading.enumerate()) - before
        wait_until(lambda: engine.requests)  # 応手分布の問い合わせ
        return strategy, game, engine

    def test_the_own_analysis_is_not_postponed(self):
        strategy, game, engine = self.start()
        assert Game._enigma_ponder_defers_own_analysis(game, Move.from_gtp("E5", player="B")) is False
        strategy._start_ponder("E5", PROBE, "B")  # 子局面を読んだ手番は従来どおり後回し
        assert Game._enigma_ponder_defers_own_analysis(game, Move.from_gtp("E5", player="B")) is True
        game._enigma_ponder_gen = 1  # ワーカーを降ろす

    def test_warming_waits_for_the_own_analysis_and_then_covers_every_reply(self):
        strategy, game, engine = self.start()
        replies = engine.requests[0]
        assert kind(replies) == "replies" and replies["node"].move.gtp() == "E5"
        replies["callback"]({"humanPolicy": human_policy(REPLIES)}, False)
        played = game.play(Move.from_gtp("E5", player="B"))
        time.sleep(0.1)
        assert len(engine.requests) == 1  # 自ノードの解析がまだ
        played.set_analysis(copy.deepcopy(ROOT), partial_result=False)
        wait_until(lambda: len(engine.requests) >= 4)
        order = []
        respond(engine, played, order, start=1)
        assert [o for o in order if o.startswith("root")] == ["root " + g for g in ("E4", "D4", "E6", "F5", "D6")]
        assert {o for o in order if o.startswith("child")} == {"child " + g for g in ("E4", "D4", "E6", "F5", "D6")}
        assert "own" not in order
        nodes = game._enigma_ponder[1]  # 相手の着手で打ち切られる側にすべて入っている
        assert all(any(r["node"] is n for n in nodes) for r in engine.requests[1:])

    @pytest.mark.parametrize("why", ["opponent moved", "new game"])
    def test_it_gives_up_when_the_position_is_gone(self, why):
        strategy, game, engine = self.start()
        engine.requests[0]["callback"]({"humanPolicy": human_policy(REPLIES)}, False)
        if why == "opponent moved":
            game._enigma_ponder_gen = 1
        else:
            engine.query_generation = 1
        assert self.workers
        for t in self.workers:
            t.join(3)
            assert not t.is_alive()
        assert len(engine.requests) == 1


class TestWhenItStarts:
    """先読みは打つ手が決まってから1回だけ始める。"""

    def turn(self, monkeypatch, first, final, probe=PROBE, active=True):
        strategy, game, engine = make()
        events = []

        def choose(self):
            if probe is not None:
                self._start_ponder(first, probe, "B")
            events.append("chosen")
            return Move.from_gtp(first, player="B"), "reason"

        def confirm(self, result):
            events.append("confirmed")
            if final != first and probe is not None:
                self._start_ponder(final, probe, "B")
            return Move.from_gtp(final, player="B"), "reason"

        monkeypatch.setattr(ai_module.Enigma9Strategy, "_generate_move", choose)
        monkeypatch.setattr(Enigma9PlusStrategy, "_confirmed_generate_move", confirm)
        monkeypatch.setattr(Enigma9PlusStrategy, "_report_lowering_active", lambda self: active)
        monkeypatch.setattr(
            Enigma9PlusStrategy, "_ponder_worker", lambda self, node, gtp, probe, player, gen, own_first=False: events.append((gtp, own_first))
        )
        move, _ = strategy._generate_move()
        wait_until(lambda: any(isinstance(e, tuple) for e in events) or move.is_pass)
        return events, move

    def test_after_the_second_reading(self, monkeypatch):
        events, _ = self.turn(monkeypatch, "E5", "E5")
        assert events == ["chosen", "confirmed", ("E5", False)]

    def test_only_for_the_move_that_is_played(self, monkeypatch):
        events, move = self.turn(monkeypatch, "E5", "D4")
        assert events == ["chosen", "confirmed", ("D4", False)] and move.gtp() == "D4"

    def test_a_move_without_probes_waits_for_the_own_analysis(self, monkeypatch):
        events, _ = self.turn(monkeypatch, "E5", "E5", probe=None)
        assert events == ["chosen", "confirmed", ("E5", True)]

    @pytest.mark.parametrize("probe", [{}, {"clean": {"moveInfos": []}, "hp": None}])
    def test_a_request_without_reply_data_also_waits_for_the_own_analysis(self, monkeypatch, probe):
        """最善手をそのまま打つ経路は、その手の子局面を読んでいなくても先読みを頼んでくる。"""
        events, _ = self.turn(monkeypatch, "E5", "E5", probe=probe)
        assert events == ["chosen", "confirmed", ("E5", True)]

    def test_a_probed_move_uses_its_probe_even_without_a_request(self, monkeypatch):
        strategy, *_ = make()
        started = []
        monkeypatch.setattr(Enigma9PlusStrategy, "_start_ponder", lambda self, *a, **k: started.append((a, k)))
        strategy._turn_probe_cache = {"E5": PROBE}
        strategy._start_turn_ponder(Move.from_gtp("E5", player="B"))
        assert started == [(("E5", PROBE, "B"), {"own_first": False})]

    def test_no_second_reading_without_report_lowering(self, monkeypatch):
        events, _ = self.turn(monkeypatch, "E5", "E5", active=False)
        assert events == ["chosen", ("E5", False)]

    def test_nothing_is_warmed_after_a_pass(self, monkeypatch):
        events, _ = self.turn(monkeypatch, "pass", "pass", probe=None)
        time.sleep(0.05)
        assert events == ["chosen", "confirmed"]

    def test_an_error_does_not_leave_the_start_on_hold(self, monkeypatch):
        strategy, *_ = make()

        def fail(self):
            raise ValueError

        monkeypatch.setattr(ai_module.Enigma9Strategy, "_generate_move", fail)
        with pytest.raises(ValueError):
            strategy._generate_move()
        assert strategy._hold_ponder is False


def test_on_complete_runs_once_after_the_final_result():
    node = GameNode(properties={"SZ": 9, "RU": "chinese", "KM": 7.0})
    engine, seen = Engine(), []
    node.analyze(engine, on_complete=lambda: seen.append(node.analysis_complete))
    engine.requests[0]["callback"](copy.deepcopy(ROOT), True)
    assert seen == []
    engine.requests[0]["callback"](copy.deepcopy(ROOT), False)
    assert seen == [True]
