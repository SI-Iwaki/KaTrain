"""難解＋（9路・13路・19路）の黒番の初手を速くするための準備（spec 2026-12-23-enigma9-speed-design.md §12）。

対局の開始を待つ間に、空の盤で初手を決めるのと同じ読みを1回だけ済ませておく。**結果は全部捨てる**＝KataGo の
NN キャッシュが温まるだけで、本番の問い合わせの条件も手の選び方も変わらない。
"""

import threading
import time

from katrain.core.ai import STRATEGY_REGISTRY, AnalysisDiscardedException
from katrain.core.board_watch import EMPTY, board_sgf
from katrain.core.constants import (
    AI_ENIGMA_9_PLUS,
    AI_ENIGMA_13_PLUS,
    AI_ENIGMA_19_PLUS,
    OUTPUT_DEBUG,
    PRIORITY_ENIGMA_PONDER,
    PRIORITY_GAME_ANALYSIS,
)
from katrain.core.game import BaseGame, KaTrainSGF
from katrain.core.opening_fast import opening_fast_window

# 空の盤を読んでおく戦略と、その盤の一辺（効果を測ったものだけ）
WARM_STRATEGIES = {AI_ENIGMA_9_PLUS: 9, AI_ENIGMA_13_PLUS: 13, AI_ENIGMA_19_PLUS: 19}
SETTLE_SEC = 0.5  # 戦略・コミの連続した変更や、監視の開始とのすれ違いが落ち着くまで待つ
READY_TIMEOUT_SEC = 60.0  # 盤用のプロセスへの切り替えと、走っている解析の終わりを待つ上限


class _QuietKaTrain:
    """準備の読みのための katrain。ログを出さず（「着手決定に」が実戦の記録に混ざる）、対局者を持たない（先読みしない）"""

    players_info = None

    def __init__(self, katrain):
        self.config = katrain.config

    def log(self, *_args, **_kwargs):
        pass


class _WarmEngine:
    """本物のエンジンへの中継ぎ。準備が不要になったら、待っている戦略に「解析は捨てられた」と見せて止める"""

    def __init__(self, engine, wanted):
        self._engine, self._wanted, self._generation = engine, wanted, engine.query_generation

    @property
    def query_generation(self):
        return self._generation if self._wanted() and self._engine.query_generation == self._generation else None

    def request_analysis(self, node, **kwargs):
        if self.query_generation is None:
            raise AnalysisDiscardedException("first move warm-up is no longer needed")
        self._engine.request_analysis(node, **{**kwargs, "priority": PRIORITY_ENIGMA_PONDER})

    def __getattr__(self, name):
        return getattr(self._engine, name)


def _opening_fast(strategy, settings, side):
    """本番の最初の解析が、難解＋19路の「序盤を速く打つ」で浅くなるか（`Game._opening_fast_applies` と同じ条件）"""
    return strategy == AI_ENIGMA_19_PLUS and opening_fast_window(
        settings.get("enigma19plus_opening_fast_moves"),
        settings.get("enigma19plus_opening_humanstyle_moves"),
        (side, side),
        0,
        0,
    )


def warm_first_move(katrain, engine, strategy, rules, komi, settings, wanted):
    """空の盤の黒番の初手を1回決めて捨てる。最後まで済んだら True、途中で不要になったら False"""
    side = WARM_STRATEGIES[strategy]
    empty = [[EMPTY] * side for _ in range(side)]
    # 監視の取り込み（__main__._do_board_watch_start）と同じ作り方＝同じ問い合わせになる
    game = BaseGame(_QuietKaTrain(katrain), move_tree=KaTrainSGF.parse_sgf(board_sgf(empty, komi, rules, "B")))
    relay = _WarmEngine(engine, wanted)
    game.engines = {"B": relay, "W": relay}
    try:
        move_maker = STRATEGY_REGISTRY[strategy](game, settings)
        game.root.analyze(relay, priority=PRIORITY_GAME_ANALYSIS, analyze_fast=_opening_fast(strategy, settings, side))
        move_maker.generate_move()
        return relay.query_generation is not None
    except AnalysisDiscardedException:
        return False
    finally:
        engine.terminate_queries(only_for_node=game.root)  # 途中でやめたときの残り。本番の初手と GPU を取り合わせない


class FirstMoveWarmer:
    """準備の読みを裏で1つだけ走らせる。次の対局までに同じ条件を同じ KataGo で済ませていれば何もしない"""

    def __init__(self, katrain, clock=time.monotonic, warm=warm_first_move):
        self.katrain, self.clock, self.warm = katrain, clock, warm
        self._lock = threading.Lock()
        self._target = None  # 今ほしい準備 (戦略, ルール, コミ)。None＝不要
        self._thread = None
        self._done = None  # 済ませた (KataGo のプロセス, 準備)

    def request(self, strategy, rules, komi):
        """この戦略・ルール・コミの準備がほしい。対象でない戦略（None も）なら、走っている準備をやめる"""
        with self._lock:
            self._target = (strategy, rules, komi) if strategy in WARM_STRATEGIES else None
            if self._target is None or (self._thread is not None and self._thread.is_alive()):
                return  # 走っているスレッドは、終わる前に _target を見直す
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def game_started(self):
        """監視する対局が始まった。準備の残りをやめ、次の対局の前にはまた準備する（1局の読みでキャッシュは入れ替わりうる）"""
        with self._lock:
            self._target = self._done = None

    def _run(self):
        while True:
            with self._lock:
                target = self._target
                if target is None:
                    self._thread = None
                    return
            try:
                self._warm_target(target)
            except Exception as e:  # 準備の失敗で対局は止めない（初手が従来の速さになるだけ）
                self.katrain.log(f"first move warm-up error: {e!r}", OUTPUT_DEBUG)
            with self._lock:
                if self._target == target:
                    self._target = None

    def _warm_target(self, target):
        strategy, rules, komi = target
        engine = self.katrain.engine

        def wanted():
            return self._target == target and self.katrain.engine is engine

        if not self._wait_ready(engine, WARM_STRATEGIES[strategy], wanted):
            return
        done = (engine.katago_process, target)
        if self._done == done:
            return
        started = self.clock()
        if self.warm(self.katrain, engine, strategy, rules, komi, self.katrain.config(f"ai/{strategy}"), wanted):
            with self._lock:
                if self._target == target:  # 済んだ直後に対局が始まっていたら、次の対局の前にやり直す
                    self._done = done
            self.katrain.log(f"First move warmed for {strategy} in {self.clock() - started:.1f}s", OUTPUT_DEBUG)

    def _wait_ready(self, engine, side, wanted):
        """落ち着くのを待ち、盤用のプロセスに切り替わって手が空くまで待つ（切り替えると NN キャッシュは空になる）"""
        started = self.clock()
        while wanted():
            waited = self.clock() - started
            if waited >= SETTLE_SEC and engine.nn_board_len == side and engine.is_idle():
                return True
            if waited > READY_TIMEOUT_SEC:
                return False
            time.sleep(0.02)
        return False
