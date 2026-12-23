from abc import ABC, abstractmethod
from dataclasses import dataclass
import copy
import heapq
import json
import math
import random
import threading
import time
from typing import Dict, List, Optional, Tuple

from katrain.core.constants import (
    AI_DEFAULT, AI_HANDICAP, AI_INFLUENCE, AI_INFLUENCE_ELO_GRID, AI_JIGO, AI_JIGO_9,
    AI_ANTIMIRROR, AI_LOCAL, AI_LOCAL_ELO_GRID, AI_PICK, AI_PICK_ELO_GRID,
    AI_POLICY, AI_RANK, AI_SCORELOSS, AI_SCORELOSS_ELO, AI_SETTLE_STONES,
    AI_SIMPLE_OWNERSHIP, AI_STRENGTH, AI_TSUMEGO, AI_TSUMEGO_SOLVER,
    AI_TENUKI, AI_TENUKI_ELO_GRID, AI_TERRITORY, AI_TERRITORY_ELO_GRID,
    AI_FIGHTING, AI_FIGHTING_SCORELOSS_ELO,
    AI_WEIGHTED, AI_WEIGHTED_ELO, CALIBRATED_RANK_ELO, OUTPUT_DEBUG,
    OUTPUT_ERROR, OUTPUT_INFO, PLAYER_AI, PLAYER_HUMAN, PRIORITY_ENIGMA_PONDER,
    PRIORITY_EXTRA_AI_QUERY, PRIORITY_TSUMEGO_SPECULATION, ADDITIONAL_MOVE_ORDER, AI_HUMAN, AI_PRO, AI_DIVERGE, AI_SIEGE, AI_HUNT, AI_HUNT_DIVERGE, AI_PARITY_9, AI_ENIGMA_9, AI_ENIGMA_13, AI_ENIGMA_19, AI_ENIGMA_13_PLUS, AI_ENIGMA_9_PLUS, AI_ENIGMA_19_PLUS, AI_MIMIC_13, AI_VEIL_9, AI_VEIL_13, AI_VEIL_19
)
from katrain.core.engine import KataGoEngine
from katrain.core.game import (
    REGION_ANALYSIS_WIDE_ROOT_NOISE,
    BaseGame,
    Game,
    GameNode,
    IllegalMoveException,
    Move,
    region_analysis_extra_settings,
)
from katrain.core.move_candidates import TRAP_MIN_DELTA_E
from katrain.core.opening_fast import (
    OPENING_FAST_CHILD_VISITS,
    OPENING_FAST_CLEAN_VISITS,
    OPENING_FAST_HP_VISITS,
    opening_fast_window,
)
from katrain.core.utils import var_to_grid, weighted_selection_without_replacement, evaluation_class

# Decorator pattern for adding classes to the registry
STRATEGY_REGISTRY = {}

def register_strategy(strategy_name):
    def decorator(strategy_class):
        STRATEGY_REGISTRY[strategy_name] = strategy_class
        return strategy_class
    return decorator


# --- Hunt Dead Stone Avoidance 定数 ---
_DEAD_OWNERSHIP_THRESHOLD = 0.85  # |ownership * player_sign| > 0.85 で死と判定
_DEAD_LOSS_MIN = 0.5              # loss > 0.5 でなければ対象外
_DEAD_WEIGHT_FACTOR = 0.05        # 検出時のweight減衰係数


def is_dead_zone_move(move_coords, ownership_grid, own_stone_coords, player_sign, loss, board_size):
    """候補手が『死んだ自石の周辺の無駄手』かを判定する。

    Args:
        move_coords: (x, y) タプル、またはパスの場合 None
        ownership_grid: 2次元配列 [y][x] → [-1, +1] の KataGo ownership
        own_stone_coords: 現プレイヤー自石の座標 set {(x, y), ...}
        player_sign: +1 (Black) or -1 (White)
        loss: 候補手の損失（目数、正=損）
        board_size: (bx, by) タプル

    Returns:
        bool: True なら減衰対象
    """
    if move_coords is None:
        return False
    if loss <= _DEAD_LOSS_MIN:
        return False

    x, y = move_coords
    bx, by = board_size

    # 条件(A): 候補点自体が強く相手地
    own_xy = ownership_grid[y][x] * player_sign
    if own_xy < -_DEAD_OWNERSHIP_THRESHOLD:
        return True

    # 条件(B): 4近傍に死んだ自石
    for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
        nx, ny = x + dx, y + dy
        if not (0 <= nx < bx and 0 <= ny < by):
            continue
        if (nx, ny) not in own_stone_coords:
            continue
        own_neighbor = ownership_grid[ny][nx] * player_sign
        if own_neighbor < -_DEAD_OWNERSHIP_THRESHOLD:
            return True

    return False


def find_connected_groups(stones: set) -> list:
    """石の座標集合を連結グループに分類する。上下左右の隣接で接続判定。

    Args:
        stones: {(x, y), ...} 形式の座標集合
    Returns:
        [set((x,y), ...), ...] 形式のグループリスト
    """
    remaining = set(stones)
    groups = []
    while remaining:
        start = next(iter(remaining))
        group = set()
        queue = [start]
        while queue:
            coord = queue.pop()
            if coord in remaining:
                remaining.discard(coord)
                group.add(coord)
                x, y = coord
                for dx, dy in [(0, 1), (0, -1), (1, 0), (-1, 0)]:
                    neighbor = (x + dx, y + dy)
                    if neighbor in remaining:
                        queue.append(neighbor)
        groups.append(group)
    return groups


def count_group_liberties(board, group_coords, board_size):
    """石群のリバティ数（呼吸点＝隣接する空点の数）を算出する。

    Args:
        board: 2D list [y][x] of chain IDs (-1 = empty)
        group_coords: set of (x, y) coordinates of the group
        board_size: (width, height)
    Returns:
        int: number of unique liberties
    """
    bx, by = board_size
    liberties = set()
    for x, y in group_coords:
        for dx, dy in [(0, 1), (0, -1), (1, 0), (-1, 0)]:
            nx, ny = x + dx, y + dy
            if 0 <= nx < bx and 0 <= ny < by and board[ny][nx] == -1:
                liberties.add((nx, ny))
    return len(liberties)


def evaluate_pursuit_targets(
    previous_targets,
    opponent_move_coords,
    current_opponent_coords,
    board,
    board_size,
    ownership_grid,
    player_sign,
    pursue_proximity,
    pursue_min_liberties,
    pursue_ownership_threshold,
):
    """前手番のターゲットに対して追撃すべきかを判定する。

    Args:
        previous_targets: list of dicts with "coords" (list of (x,y)) and "size" (int)
        opponent_move_coords: (x, y) of opponent's last move, or None
        current_opponent_coords: set of (x, y) of current opponent stones on board
        board: 2D list [y][x] of chain IDs (-1 = empty)
        board_size: (width, height)
        ownership_grid: 2D list [y][x] of ownership values, or None
        player_sign: 1 for Black, -1 for White
        pursue_proximity: max Chebyshev distance for "near target" detection
        pursue_min_liberties: liberty count threshold for unconditional pursuit
        pursue_ownership_threshold: base ownership threshold for pursuit decision
    Returns:
        list of (target_score, instability, group_coords_set) to inject into targets
    """
    if not previous_targets or opponent_move_coords is None:
        return []

    pursuit_targets = []
    ox, oy = opponent_move_coords

    for prev_target in previous_targets:
        prev_coords = set(tuple(c) for c in prev_target["coords"])
        prev_size = prev_target["size"]

        # Check proximity: is opponent's move near this previous target?
        min_dist = min(
            max(abs(ox - cx), abs(oy - cy))  # Chebyshev distance
            for cx, cy in prev_coords
        )
        if min_dist > pursue_proximity:
            continue

        # Step 1: Are stones still on the board?
        surviving_coords = prev_coords & current_opponent_coords
        if not surviving_coords:
            continue

        # Re-group surviving stones (some may have been captured)
        groups = find_connected_groups(surviving_coords)
        for group in groups:
            group_size = len(group)

            # Step 2: Liberty check
            liberties = count_group_liberties(board, group, board_size)
            if liberties >= pursue_min_liberties:
                # Unconditional pursuit
                instability = max(0.2, min(1.0, liberties * 0.1))
                target_score = group_size * instability
                pursuit_targets.append((target_score, instability, group))
                continue

            # Step 3: Ownership check
            if ownership_grid is not None:
                total_ownership = sum(ownership_grid[y][x] for x, y in group)
                avg_ownership = total_ownership / group_size
                abs_ownership = abs(avg_ownership)

                # Adjust threshold by group size
                threshold = pursue_ownership_threshold
                if group_size >= 15:
                    threshold += 0.10
                elif group_size >= 10:
                    threshold += 0.05

                if abs_ownership < threshold:
                    # Ownership not confirmed enough — pursue
                    instability = max(0.2, 1.0 - abs_ownership)
                    target_score = group_size * instability
                    pursuit_targets.append((target_score, instability, group))

    return pursuit_targets


def find_targets(game, cn, min_group_size, instability_min):
    """ターゲットとなる不安定な相手石群を特定する（共有関数）。

    Args:
        game: Game オブジェクト（stones, board_size, katrain.log にアクセス）
        cn: GameNode オブジェクト（ownership, next_player にアクセス）
        min_group_size: ターゲットとする最小グループサイズ
        instability_min: ターゲット判定の最小不安定度
    Returns:
        [(target_score, instability, group_coords_set), ...] スコア降順
    """
    board_size = game.board_size
    ownership = cn.ownership
    if not ownership:
        game.katrain.log("[find_targets] No ownership data available", OUTPUT_DEBUG)
        return []

    ownership_grid = var_to_grid(ownership, board_size)

    opponent_coords = set()
    for s in game.stones:
        if s.player != cn.next_player and s.coords:
            opponent_coords.add(s.coords)

    if not opponent_coords:
        return []

    groups = find_connected_groups(opponent_coords)

    targets = []
    for group in groups:
        if len(group) < min_group_size:
            continue

        total_ownership = 0.0
        for x, y in group:
            total_ownership += ownership_grid[y][x]
        avg_ownership = total_ownership / len(group)

        instability = 1.0 - abs(avg_ownership)
        if instability < instability_min:
            continue

        target_score = len(group) * instability
        targets.append((target_score, instability, group))

    targets.sort(key=lambda t: t[0], reverse=True)

    if targets:
        top = targets[0]
        game.katrain.log(
            f"[find_targets] Primary target: size={len(top[2])}, instability={top[1]:.2f}, score={top[0]:.2f}",
            OUTPUT_DEBUG,
        )

    return targets


def interp_ix(lst, x):
    i = 0
    while i + 1 < len(lst) - 1 and lst[i + 1] < x:
        i += 1
    t = max(0, min(1, (x - lst[i]) / (lst[i + 1] - lst[i])))
    return i, t

def interp1d(lst, x):
    xs, ys = zip(*lst)
    i, t = interp_ix(xs, x)
    return (1 - t) * ys[i] + t * ys[i + 1]

def interp2d(gridspec, x, y):
    xs, ys, matrix = gridspec
    i, t = interp_ix(xs, x)
    j, s = interp_ix(ys, y)
    return (
        matrix[j][i] * (1 - t) * (1 - s)
        + matrix[j][i + 1] * t * (1 - s)
        + matrix[j + 1][i] * (1 - t) * s
        + matrix[j + 1][i + 1] * t * s
    )

def ai_rank_estimation(strategy, settings) -> int:
    if strategy in [AI_DEFAULT, AI_HANDICAP, AI_JIGO, AI_JIGO_9, AI_PRO]:
        return 9
    if strategy == AI_RANK:
        return 1 - settings["kyu_rank"]
    if strategy == AI_HUMAN:
        return 1 - settings["human_kyu_rank"]
    if strategy == AI_DIVERGE:
        return 1 - settings.get("human_kyu_rank", -8)

    if strategy in [AI_WEIGHTED, AI_SCORELOSS, AI_LOCAL, AI_TENUKI, AI_TERRITORY, AI_INFLUENCE, AI_FIGHTING, AI_PICK]:
        if strategy == AI_WEIGHTED:
            elo = interp1d(AI_WEIGHTED_ELO, settings["weaken_fac"])
        if strategy == AI_SCORELOSS:
            elo = interp1d(AI_SCORELOSS_ELO, settings["strength"])
        if strategy == AI_PICK:
            elo = interp2d(AI_PICK_ELO_GRID, settings["pick_frac"], settings["pick_n"])
        if strategy == AI_LOCAL:
            elo = interp2d(AI_LOCAL_ELO_GRID, settings["pick_frac"], settings["pick_n"])
        if strategy == AI_TENUKI:
            elo = interp2d(AI_TENUKI_ELO_GRID, settings["pick_frac"], settings["pick_n"])
        if strategy == AI_TERRITORY:
            elo = interp2d(AI_TERRITORY_ELO_GRID, settings["pick_frac"], settings["pick_n"])
        if strategy == AI_INFLUENCE:
            elo = interp2d(AI_INFLUENCE_ELO_GRID, settings["pick_frac"], settings["pick_n"])
        if strategy == AI_FIGHTING:
            fighting_mode = settings.get("fighting_mode", "classic")
            if fighting_mode == "human":
                elo = 1700  # 9-dan humanSL + score filtering
            elif fighting_mode == "scoreloss":
                elo = interp1d(AI_FIGHTING_SCORELOSS_ELO, settings.get("fighting_max_loss", 3.0))
            else:  # classic
                elo = interp2d(AI_PICK_ELO_GRID, settings["pick_frac"], settings["pick_n"])

        kyu = interp1d(CALIBRATED_RANK_ELO, elo)
        return 1 - kyu
    else:
        return AI_STRENGTH[strategy]

def game_report(game, thresholds, depth_filter=None):
    cn = game.current_node
    nodes = cn.nodes_from_root
    while cn.children:  # main branch
        cn = cn.children[0]
        nodes.append(cn)

    x, y = game.board_size
    depth_filter = [math.ceil(board_frac * x * y) for board_frac in depth_filter or (0, 1e9)]
    nodes = [n for n in nodes if n.move and not n.is_root and depth_filter[0] <= n.depth < depth_filter[1]]
    histogram = [{"B": 0, "W": 0} for _ in thresholds]
    ai_top_move_count = {"B": 0, "W": 0}
    ai_approved_move_count = {"B": 0, "W": 0}
    player_ptloss = {"B": [], "W": []}
    weights = {"B": [], "W": []}

    for n in nodes:
        points_lost = n.points_lost
        if n.points_lost is None:
            continue
        else:
            points_lost = max(0, points_lost)
        bucket = len(thresholds) - 1 - evaluation_class(points_lost, thresholds)
        player_ptloss[n.player].append(points_lost)
        histogram[bucket][n.player] += 1
        cands = n.parent.candidate_moves
        filtered_cands = [d for d in cands if d["order"] < ADDITIONAL_MOVE_ORDER and "prior" in d]
        weight = min(
            1.0,
            sum([max(d["pointsLost"], 0) * d["prior"] for d in filtered_cands])
            / (sum(d["prior"] for d in filtered_cands) or 1e-6),
        )  # complexity capped at 1
        # adj_weight between 0.05 - 1, dependent on difficulty and points lost
        adj_weight = max(0.05, min(1.0, max(weight, points_lost / 4)))
        weights[n.player].append((weight, adj_weight))
        if n.parent.analysis_complete:
            ai_top_move_count[n.player] += int(cands[0]["move"] == n.move.gtp())
            ai_approved_move_count[n.player] += int(
                n.move.gtp()
                in [d["move"] for d in filtered_cands if d["order"] == 0 or (d["pointsLost"] < 0.5 and d["order"] < 5)]
            )

    wt_loss = {
        bw: sum(s * aw for s, (w, aw) in zip(player_ptloss[bw], weights[bw]))
        / (sum(aw for _, aw in weights[bw]) or 1e-6)
        for bw in "BW"
    }
    sum_stats = {
        bw: (
            {
                "accuracy": 100 * 0.75 ** wt_loss[bw],
                "complexity": sum(w for w, aw in weights[bw]) / len(player_ptloss[bw]),
                "mean_ptloss": sum(player_ptloss[bw]) / len(player_ptloss[bw]),
                "weighted_ptloss": wt_loss[bw],
                "ai_top_move": ai_top_move_count[bw] / len(player_ptloss[bw]),
                "ai_top5_move": ai_approved_move_count[bw] / len(player_ptloss[bw]),
            }
            if len(player_ptloss[bw]) > 0
            else {}
        )
        for bw in "BW"
    }
    return sum_stats, histogram, player_ptloss

def fmt_moves(moves: List[Tuple[float, Move]]):
    return ", ".join(f"{mv.gtp()} ({p:.2%})" for p, mv in moves)

# Utility functions from the original code
def policy_weighted_move(policy_moves, lower_bound, weaken_fac):
    lower_bound, weaken_fac = max(0, lower_bound), max(0.01, weaken_fac)
    weighted_coords = [
        (pv, pv ** (1 / weaken_fac), move) for pv, move in policy_moves if pv > lower_bound and not move.is_pass
    ]
    if weighted_coords:
        top = weighted_selection_without_replacement(weighted_coords, 1)[0]
        move = top[2]
        ai_thoughts = f"Playing policy-weighted random move {move.gtp()} ({top[0]:.1%}) from {len(weighted_coords)} moves above lower_bound of {lower_bound:.1%}."
    else:
        move = policy_moves[0][1]
        ai_thoughts = f"Playing top policy move because no non-pass move > above lower_bound of {lower_bound:.1%}."
    return move, ai_thoughts

def generate_influence_territory_weights(ai_mode, ai_settings, policy_grid, size):
    thr_line = ai_settings["threshold"] - 1  # zero-based
    if ai_mode == AI_INFLUENCE:
        weight = lambda x, y: (1 / ai_settings["line_weight"]) ** (  # noqa E731
            max(0, thr_line - min(size[0] - 1 - x, x)) + max(0, thr_line - min(size[1] - 1 - y, y))
        )  # noqa E731
    else:
        weight = lambda x, y: (1 / ai_settings["line_weight"]) ** (  # noqa E731
            max(0, min(size[0] - 1 - x, x, size[1] - 1 - y, y) - thr_line)
        )
    weighted_coords = [
        (policy_grid[y][x] * weight(x, y), weight(x, y), x, y)
        for x in range(size[0])
        for y in range(size[1])
        if policy_grid[y][x] > 0
    ]
    ai_thoughts = f"Generated weights for {ai_mode} according to weight factor {ai_settings['line_weight']} and distance from {thr_line + 1}th line. "
    return weighted_coords, ai_thoughts

def generate_local_tenuki_weights(ai_mode, ai_settings, policy_grid, cn, size):
    var = ai_settings["stddev"] ** 2
    mx, my = cn.move.coords
    weighted_coords = [
        (policy_grid[y][x], math.exp(-0.5 * ((x - mx) ** 2 + (y - my) ** 2) / var), x, y)
        for x in range(size[0])
        for y in range(size[1])
        if policy_grid[y][x] > 0
    ]
    ai_thoughts = f"Generated weights based on one minus gaussian with variance {var} around coordinates {mx},{my}. "
    if ai_mode == AI_TENUKI:
        weighted_coords = [(p, 1 - w, x, y) for p, w, x, y in weighted_coords]
        ai_thoughts = (
            f"Generated weights based on one minus gaussian with variance {var} around coordinates {mx},{my}. "
        )
    return weighted_coords, ai_thoughts

def generate_fighting_weights(ai_settings, policy_grid, game, cn, size):
    unsettled_power = ai_settings.get("unsettled_power", 2.0)
    prox_stddev = ai_settings.get("proximity_stddev", 3.0)
    prox_var = prox_stddev ** 2

    # Build opponent stone positions
    next_player = cn.next_player
    opponent_coords = [s.coords for s in game.stones if s.player != next_player]

    # Build ownership grid if available
    ownership_grid = None
    if cn.ownership:
        ownership_grid = var_to_grid(cn.ownership, size)

    weighted_coords = []
    for x in range(size[0]):
        for y in range(size[1]):
            if policy_grid[y][x] <= 0:
                continue

            # Unsettledness weight
            if ownership_grid is not None:
                unsettled = (1.0 - abs(ownership_grid[y][x])) ** unsettled_power
            else:
                unsettled = 1.0

            # Proximity to opponent stones weight
            if opponent_coords:
                min_dist_sq = min((x - ox) ** 2 + (y - oy) ** 2 for ox, oy in opponent_coords)
                prox_weight = math.exp(-0.5 * min_dist_sq / prox_var)
            else:
                prox_weight = 1.0

            weight = max(unsettled * prox_weight, 1e-6)
            weighted_coords.append((policy_grid[y][x], weight, x, y))

    ai_thoughts = (
        f"Generated fighting weights with unsettled_power={unsettled_power}, "
        f"proximity_stddev={prox_stddev}, "
        f"opponent_stones={len(opponent_coords)}. "
    )
    return weighted_coords, ai_thoughts

class AnalysisDiscardedException(Exception):
    """The analysis a strategy was waiting for was thrown away, so there is nothing left to wait for."""


class AIStrategy(ABC):
    """Base strategy class for AI move generation"""

    def __init__(self, game: Game, ai_settings: Dict):
        self.game = game
        self.settings = ai_settings
        self.cn = game.current_node
        self.strategy_name = self.__class__.__name__
        # A new game or an engine restart discards outstanding queries without calling back, so
        # remember which generation our work belongs to and stop waiting once the engine moves past it
        # (上流 v1.20.0). エンジンは id で引く＝どの待ちループからも引数なしで検査できる。
        # query_generation を持たないスタブエンジン（テスト・デバッグ CLI）は検査対象外
        self.query_generations = {
            id(engine): engine.query_generation
            for engine in getattr(game, "engines", {}).values()
            if hasattr(engine, "query_generation")
        }
        self.game.katrain.log(f"Initializing {self.strategy_name} with settings: {self.settings}", OUTPUT_DEBUG)

    @abstractmethod
    def generate_move(self) -> Tuple[Move, str]:
        """Generate a move and explanation"""
        pass

    def raise_if_discarded(self, engine=None, player=None):
        """Abort if the engine threw our queries away -- nothing will ever call back for them.

        `engine` を省略すると `game.engines` の全エンジンを検査する（戦略の待ちループはエンジン変数の
        持ち方がまちまちなので、引数なしで呼べるようにしてある。`player` は上流互換の飾り）。
        """
        engines = [engine] if engine is not None else list(getattr(self.game, "engines", {}).values())
        for e in engines:
            generation = self.query_generations.get(id(e))
            if generation is not None and getattr(e, "query_generation", generation) != generation:
                raise AnalysisDiscardedException(
                    f"analysis for {self.strategy_name} discarded by a new game or an engine restart"
                )

    def request_analysis(self, extra_settings: Dict) -> Optional[Dict]:
        """Helper to request additional analysis with custom settings"""
        self.game.katrain.log(f"[{self.strategy_name}] Requesting analysis with settings: {extra_settings}", OUTPUT_DEBUG)
        error = False
        analysis = None

        def set_analysis(a, partial_result):
            nonlocal analysis
            if not partial_result:
                analysis = a
                self.game.katrain.log(f"[{self.strategy_name}] Analysis received", OUTPUT_DEBUG)

        def set_error(a):
            nonlocal error
            self.game.katrain.log(f"[{self.strategy_name}] Error in additional analysis query: {a}", OUTPUT_ERROR)
            error = True

        engine = self.game.engines[self.cn.player]
        engine.request_analysis(
            self.cn,
            callback=set_analysis,
            error_callback=set_error,
            priority=PRIORITY_EXTRA_AI_QUERY,
            ownership=False,
            extra_settings=extra_settings,
        )
        self.game.katrain.log(f"[{self.strategy_name}] Waiting for analysis to complete...", OUTPUT_DEBUG)
        while not (error or analysis):
            self.raise_if_discarded()
            time.sleep(0.01)  # TODO: prevent deadlock if esc, check node in queries?
            engine.check_alive(exception_if_dead=True)
        
        if analysis:
            self.game.katrain.log(f"[{self.strategy_name}] Analysis completed successfully", OUTPUT_DEBUG)
        return analysis
    
    def wait_for_analysis(self):
        """Wait for the analysis to complete"""
        self.game.katrain.log(f"[{self.strategy_name}] Waiting for regular analysis to complete...", OUTPUT_DEBUG)
        while not self.cn.analysis_complete:
            self.raise_if_discarded()
            time.sleep(0.01)
            self.game.engines[self.cn.next_player].check_alive(exception_if_dead=True)
        self.game.katrain.log(f"[{self.strategy_name}] Regular analysis completed", OUTPUT_DEBUG)
    
    def should_play_top_move(self, policy_moves, top_5_pass, override=0.0, overridetwo=1.0):
        """Check if we should play the top policy move, regardless of strategy"""
        top_policy_move = policy_moves[0][1]
        self.game.katrain.log(f"[{self.strategy_name}] Checking if should play top move. Top move: {top_policy_move.gtp()} ({policy_moves[0][0]:.2%})", OUTPUT_DEBUG)
        self.game.katrain.log(f"[{self.strategy_name}] Override thresholds: single={override:.2%}, combined={overridetwo:.2%}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[{self.strategy_name}] Top 5 pass: {top_5_pass}", OUTPUT_DEBUG)
        
        if top_5_pass:
            self.game.katrain.log(f"[{self.strategy_name}] Playing top move because pass is in top 5", OUTPUT_DEBUG)
            return top_policy_move, "Playing top one because one of them is pass."
        
        if policy_moves[0][0] > override:
            self.game.katrain.log(f"[{self.strategy_name}] Playing top move because weight {policy_moves[0][0]:.2%} > override {override:.2%}", OUTPUT_DEBUG)
            return top_policy_move, f"Top policy move has weight > {override:.1%}, so overriding other strategies."
            
        if policy_moves[0][0] + policy_moves[1][0] > overridetwo:
            combined = policy_moves[0][0] + policy_moves[1][0]
            self.game.katrain.log(f"[{self.strategy_name}] Playing top move because combined weight {combined:.2%} > overridetwo {overridetwo:.2%}", OUTPUT_DEBUG)
            return top_policy_move, f"Top two policy moves have cumulative weight > {overridetwo:.1%}, so overriding other strategies."
        
        self.game.katrain.log(f"[{self.strategy_name}] No override condition met, continuing with strategy", OUTPUT_DEBUG)    
        return None, ""

@register_strategy(AI_DEFAULT)
class DefaultStrategy(AIStrategy):
    """Default strategy - simply plays the top move from the engine"""
    
    def generate_move(self) -> Tuple[Move, str]:
        self.game.katrain.log(f"[DefaultStrategy] Starting move generation", OUTPUT_DEBUG)
        self.wait_for_analysis()
        
        candidate_moves = self.cn.candidate_moves
        self.game.katrain.log(f"[DefaultStrategy] Analysis found {len(candidate_moves)} candidate moves", OUTPUT_DEBUG)
        
        if not candidate_moves:
            self.game.katrain.log(f"[DefaultStrategy] No candidate moves found, will play pass", OUTPUT_DEBUG)
            top_cand = Move(is_pass=True, player=self.cn.next_player)
        else:
            top_move_data = candidate_moves[0]
            top_cand = Move.from_gtp(top_move_data["move"], player=self.cn.next_player)
            self.game.katrain.log(f"[DefaultStrategy] Top move: {top_cand.gtp()} with stats: {top_move_data}", OUTPUT_DEBUG)
        
        ai_thoughts = f"Default strategy found {len(candidate_moves)} moves returned from the engine and chose {top_cand.gtp()} as top move"
        self.game.katrain.log(f"[DefaultStrategy] Final decision: {top_cand.gtp()}", OUTPUT_DEBUG)
        
        return top_cand, ai_thoughts

@register_strategy(AI_HANDICAP)
class HandicapStrategy(AIStrategy):
    """Handicap strategy - uses playoutDoublingAdvantage to analyze the position"""
    
    def generate_move(self) -> Tuple[Move, str]:
        self.game.katrain.log(f"[HandicapStrategy] Starting move generation", OUTPUT_DEBUG)
        
        # Calculate PDA (Playout Doubling Advantage)
        pda = self.settings["pda"]
        self.game.katrain.log(f"[HandicapStrategy] Initial PDA from settings: {pda}", OUTPUT_DEBUG)
        
        if self.settings["automatic"]:
            n_handicaps = len(self.game.root.get_list_property("AB", []))
            MOVE_VALUE = 14  # could be rules dependent
            b_stones_advantage = max(n_handicaps - 1, 0) - (self.cn.komi - MOVE_VALUE / 2) / MOVE_VALUE
            pda = min(3, max(-3, -b_stones_advantage * (3 / 8)))  # max PDA at 8 stone adv, normal 9 stone game is 8.46
            
            self.game.katrain.log(f"[HandicapStrategy] Automatic PDA calculation:", OUTPUT_DEBUG)
            self.game.katrain.log(f"[HandicapStrategy] - Handicap stones: {n_handicaps}", OUTPUT_DEBUG)
            self.game.katrain.log(f"[HandicapStrategy] - Komi: {self.cn.komi}", OUTPUT_DEBUG)
            self.game.katrain.log(f"[HandicapStrategy] - Stone advantage: {b_stones_advantage}", OUTPUT_DEBUG)
            self.game.katrain.log(f"[HandicapStrategy] - Calculated PDA: {pda}", OUTPUT_DEBUG)
        
        # Request additional analysis with PDA
        self.game.katrain.log(f"[HandicapStrategy] Requesting analysis with PDA={pda}", OUTPUT_DEBUG)
        handicap_analysis = self.request_analysis(
            {"playoutDoublingAdvantage": pda, "playoutDoublingAdvantagePla": "BLACK"}
        )
        
        if not handicap_analysis:
            self.game.katrain.log("[HandicapStrategy] Error getting handicap-based move, falling back to DefaultStrategy", OUTPUT_ERROR)
            return DefaultStrategy(self.game, self.settings).generate_move()
        
        self.wait_for_analysis()
        
        candidate_moves = handicap_analysis["moveInfos"]
        self.game.katrain.log(f"[HandicapStrategy] Analysis returned {len(candidate_moves)} candidate moves", OUTPUT_DEBUG)
        
        # Get top candidate move
        top_move_data = candidate_moves[0]
        top_cand = Move.from_gtp(top_move_data["move"], player=self.cn.next_player)
        
        # Log details about the top move
        self.game.katrain.log(f"[HandicapStrategy] Top move: {top_cand.gtp()}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[HandicapStrategy] Score lead: {handicap_analysis['rootInfo']['scoreLead']}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[HandicapStrategy] Win rate: {handicap_analysis['rootInfo']['winrate']}", OUTPUT_DEBUG)
        
        ai_thoughts = f"Handicap strategy found {len(candidate_moves)} moves returned from the engine and chose {top_cand.gtp()} as top move. PDA based score {self.cn.format_score(handicap_analysis['rootInfo']['scoreLead'])} and win rate {self.cn.format_winrate(handicap_analysis['rootInfo']['winrate'])}"
        
        self.game.katrain.log(f"[HandicapStrategy] Final decision: {top_cand.gtp()}", OUTPUT_DEBUG)
        return top_cand, ai_thoughts

@register_strategy(AI_ANTIMIRROR)
class AntimirrorStrategy(AIStrategy):
    """Antimirror strategy - uses antiMirror to analyze the position"""
    
    def generate_move(self) -> Tuple[Move, str]:
        self.game.katrain.log(f"[AntimirrorStrategy] Starting move generation", OUTPUT_DEBUG)
        
        # Request analysis with antimirror option
        self.game.katrain.log(f"[AntimirrorStrategy] Requesting analysis with antiMirror=True", OUTPUT_DEBUG)
        antimirror_analysis = self.request_analysis({"antiMirror": True})
        
        if not antimirror_analysis:
            self.game.katrain.log("[AntimirrorStrategy] Error getting antimirror move, falling back to DefaultStrategy", OUTPUT_ERROR)
            return DefaultStrategy(self.game, self.settings).generate_move()
        
        self.wait_for_analysis()
        
        candidate_moves = antimirror_analysis["moveInfos"]
        self.game.katrain.log(f"[AntimirrorStrategy] Analysis returned {len(candidate_moves)} candidate moves", OUTPUT_DEBUG)
        
        # Get top candidate move
        top_move_data = candidate_moves[0]
        top_cand = Move.from_gtp(top_move_data["move"], player=self.cn.next_player)
        
        # Log details about the top move
        self.game.katrain.log(f"[AntimirrorStrategy] Top move: {top_cand.gtp()}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[AntimirrorStrategy] Score lead: {antimirror_analysis['rootInfo']['scoreLead']}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[AntimirrorStrategy] Win rate: {antimirror_analysis['rootInfo']['winrate']}", OUTPUT_DEBUG)
        
        # Log the top 3 moves for comparison
        for i, move_data in enumerate(candidate_moves[:3]):
            move = Move.from_gtp(move_data["move"], player=self.cn.next_player)
            self.game.katrain.log(f"[AntimirrorStrategy] Move #{i+1}: {move.gtp()} - visits: {move_data.get('visits', 'N/A')}, points lost: {move_data.get('pointsLost', 'N/A')}", OUTPUT_DEBUG)
        
        ai_thoughts = f"AntiMirror strategy found {len(candidate_moves)} moves returned from the engine and chose {top_cand.gtp()} as top move. antiMirror based score {self.cn.format_score(antimirror_analysis['rootInfo']['scoreLead'])} and win rate {self.cn.format_winrate(antimirror_analysis['rootInfo']['winrate'])}"
        
        self.game.katrain.log(f"[AntimirrorStrategy] Final decision: {top_cand.gtp()}", OUTPUT_DEBUG)
        return top_cand, ai_thoughts


# ==============================================================================
# JigoStrategy pure-function helpers
# ==============================================================================
def _jigo_filter_candidates(candidates, max_loss, min_hp):
    """フィルタ通過手のみを返す。各候補は {move, score, loss, hp} を持つ dict。"""
    return [c for c in candidates if c["loss"] <= max_loss and c["hp"] >= min_hp]


# humanPolicy ハードフロア（これ以下には絶対に緩和しない）
MIN_HP_HARD_FLOOR = 0.005


def _jigo_relax_filters(candidates, max_loss, min_hp, hard_floor=MIN_HP_HARD_FLOOR):
    """両フィルタ不通過時の段階緩和。

    返り値: (filtered_list, reason) — reason は "hp_half" / "hp_quarter" / "loss_150" / "safety_valve"。
    hp×0.5 → hp×0.25 → loss×1.5 → safety valve。

    各段階で hp 閾値は max(min_hp × factor, hard_floor) でクリップされる。
    """
    reason_map = [("hp_half", 0.5), ("hp_quarter", 0.25)]
    for reason, hp_factor in reason_map:
        threshold = max(min_hp * hp_factor, hard_floor)
        f = [c for c in candidates
             if c["loss"] <= max_loss and c["hp"] >= threshold]
        if f:
            return f, reason
    threshold = max(min_hp * 0.25, hard_floor)
    f = [c for c in candidates
         if c["loss"] <= max_loss * 1.5 and c["hp"] >= threshold]
    if f:
        return f, "loss_150"
    # Safety valve: 先頭候補（呼び出し側で KataGo 最善手が先頭に来るよう渡す前提）
    return ([candidates[0]] if candidates else []), "safety_valve"


# 鋭手除外用バッファ（KataGo scoreLead の微細ノイズを許容）
SHARP_EPSILON = 0.5


def _jigo_exclude_sharp_moves(candidates, current_lead, epsilon=SHARP_EPSILON):
    """圧勝時に「現在リードをさらに広げる手」を除外する。

    score > current_lead + epsilon の候補を落とす。
    除外結果が空になる場合は元のリストを返す（安全弁）。
    """
    non_sharp = [c for c in candidates if c["score"] <= current_lead + epsilon]
    return non_sharp if non_sharp else candidates


# area scoring（中国ルール等）でパスを「最善とほぼ同等」と見なす目数差
_AREA_PASS_MARGIN = 0.5


def _area_scoring_should_pass(moves, pass_loss, pass_margin=_AREA_PASS_MARGIN):
    """area scoring（中国ルール等）でパスを強制すべきか。

    **目数だけでは決められない**: area scoring ではダメを詰めても点数が動かない
    （交互に詰める限り差し引きゼロ）ため、「ダメが残っている局面」と「本当の
    終局」がどちらも 0 目差に見える。実測 2026-08-06（13路・中国ルール・実戦
    ログ game_20260806_011214）: ダメが13個残る手数119で pass_loss=0.10 目
    しかなく、目数だけのゲートは打てる手が41手あるのにパスを強制した。

    **人間モデルは区別できる**: 同じ局面の humanPolicy(pass)=0.0000、ダメを
    詰め切った後は 0.37〜0.75。そこで目数条件に humanPolicy 条件を AND する。
    自己対局の実測では ply0〜12 でダメを13個すべて詰めてから ply28 で両者
    パス＝正常終局する（無限対局にならない）。

    Args:
        moves: [(Move, weight)] の候補リスト。weight は humanPolicy 由来
        pass_loss: パスの損失（目・現プレイヤー視点）。**None なら パスしない**
            （KataGo が pass を評価していない＝目数の証拠が無い場合の保守側）
        pass_margin: パスを「ほぼ最善」と見なす目数差
    Returns:
        True ならパスを強制する
    """
    pass_weight = None
    best_non_pass = None
    for m, w in moves:
        if m.is_pass:
            pass_weight = w if pass_weight is None else max(pass_weight, w)
        elif best_non_pass is None or w > best_non_pass:
            best_non_pass = w
    return _pass_preferred(pass_weight, best_non_pass, pass_loss, pass_margin)


def _pass_preferred(pass_weight, best_non_pass, pass_loss, pass_margin=_AREA_PASS_MARGIN):
    """`_area_scoring_should_pass` の判定本体（humanPolicy の重み比較 AND 目数条件）。

    pass_weight / best_non_pass は humanPolicy 由来の重み（None＝無い）。
    Enigma の終局判定（`enigma9_terminal_pass`）と共有する。
    """
    if pass_weight is None:
        return False
    if pass_loss is None or pass_loss >= pass_margin:
        return False
    # 同着はパス側に倒す（打ち続けて終局しないより安全）
    return best_non_pass is None or pass_weight >= best_non_pass


# ヨセ委譲の盤サイズ別スライダーキー（board_size → (設定キー, 既定手数)）
# 19路150 / 9路30 は deception phase3 開始手数と一致（deception の ON/OFF で
# 切替タイミングが動かない）。13路の phase3 開始 83 はスライダーの5刻みに
# 乗らないので、他戦略と同じ共通規約 ceil(0.5 x 169) = 85 を採る。
_JIGO_ENDGAME_MOVE_KEYS = {
    19: ("jigo_endgame_move", 150),
    13: ("jigo_endgame_move_13", 85),
    9: ("jigo9_endgame_move", 30),
}


def _jigo_endgame_threshold(board_size, settings):
    """ヨセ委譲を開始する手数。

    19/13/9 路は盤サイズ別スライダー、それ以外は他戦略と同じ共通規約
    ceil(0.5 × 盤面マス数) にフォールバックする。
    board_size は max(width, height)（既存の呼び出し規約）。
    GUI スライダーは float で保存されるので int() で丸める。
    """
    key_default = _JIGO_ENDGAME_MOVE_KEYS.get(board_size)
    if key_default is None:
        return math.ceil(0.5 * board_size * board_size)
    key, default = key_default
    return int(settings.get(key, default))


def _jigo_endgame_handoff(board_size, move_num, last_lead, target_score, settings, sticky=False):
    """HumanStyle 9段へ委譲すべきか。

    条件: チェックボックス ON かつ
          （sticky＝既に委譲済み）または
          （手数が閾値以上 かつ last_lead が target_score 以上）

    last_lead は前手のキャッシュ（None なら未到達扱い＝委譲しない）。
    比較対象は**ユーザー設定の target_score** であって deception の eff_target
    ではない。phase1/2 の eff_target は負なので、それと比べると「設計どおり
    劣勢に留まっている状態」を到達とみなして即委譲してしまう。
    """
    if not settings.get("jigo_endgame_humanstyle", False):
        return False
    if sticky:
        return True
    if move_num < _jigo_endgame_threshold(board_size, settings):
        return False
    return last_lead is not None and last_lead >= target_score


# 動的 rank 降格の chain（下位 → 上位）
_JIGO_RANK_CHAIN = ["rank_5d", "rank_7d", "rank_9d"]


def _select_rank_by_lead(current_lead, target_score_max, base_profile,
                          delta_1=5, delta_2=15):
    """リードが target_max を超えた度合いに応じて humanSL rank を降格する。

    - delta ≤ delta_1           : base_profile そのまま
    - delta_1 < delta ≤ delta_2 : base_profile より 1段下（9d→7d, 7d→5d, 5d→5d）
    - delta > delta_2           : 一気に rank_5d まで下げる

    base_profile が _JIGO_RANK_CHAIN に含まれない場合はそのまま返す。
    delta_1 / delta_2 は校正実験で調整可能（デフォルトは校正前の初期値）。
    """
    if delta_1 >= delta_2:
        raise ValueError(f"delta_1 ({delta_1}) must be < delta_2 ({delta_2})")
    if base_profile not in _JIGO_RANK_CHAIN:
        return base_profile
    delta = current_lead - target_score_max
    idx = _JIGO_RANK_CHAIN.index(base_profile)
    if delta > delta_2:
        new_idx = 0  # rank_5d 固定
    elif delta > delta_1:
        new_idx = max(0, idx - 1)
    else:
        new_idx = idx
    return _JIGO_RANK_CHAIN[new_idx]


# ----------------------------------------------------------------
# Jigo deception Phase 機構
# ----------------------------------------------------------------
# 手数ベースの phase 境界（盤面サイズ → [(境界手数, phase 名), ...]）
JIGO_DECEPTION_PHASE_TABLE = {
    19: [(30, "phase1"), (80, "phase2"), (150, "phase3")],
    13: [(17, "phase1"), (44, "phase2"), (83, "phase3")],
}

# (board_size, phase) → (target_score, target_score_max) または None
# None は「ユーザ設定 target_score / target_score_max をそのまま使用」を意味
JIGO_DECEPTION_TARGETS = {
    (19, "phase0"): None,
    (19, "phase1"): (-3.0, -2.0),
    (19, "phase2"): (-1.5, -0.5),
    (19, "phase3"): None,
    (13, "phase0"): None,
    (13, "phase1"): (-2.0, -1.0),
    (13, "phase2"): (-1.0,  0.0),
    (13, "phase3"): None,
}

# 過剰優勢/過剰劣勢の安全弁閾値（目数）
JIGO_DECEPTION_SAFETY_OVERSHOOT = 5.0


def _jigo_resolve_phase(board_size, move_num, current_lead,
                        phase_table_override=None, target_overrides=None):
    """手数 + 安全弁から有効 phase を返す。

    Args:
        board_size: 19/13/9 等。テーブル未登録なら 19 路にフォールバック
        move_num: 1-indexed の現在手数（self.cn.depth 相当）
        current_lead: 前ターンの current_lead（None なら安全弁スキップ）
        phase_table_override: 指定すると JIGO_DECEPTION_PHASE_TABLE の代わりに
            このリスト [(境界手数, phase 名), ...] を使う。13路スライダー用。
        target_overrides: 指定すると JIGO_DECEPTION_TARGETS の代わりに
            このdict {"phase1": (target, target_max), "phase2": (...)} で
            安全弁の target_max を判定する。13路スライダー用。

    Returns:
        "phase0" | "phase1" | "phase2" | "phase3"
    """
    table = phase_table_override if phase_table_override is not None else \
        JIGO_DECEPTION_PHASE_TABLE.get(board_size, JIGO_DECEPTION_PHASE_TABLE[19])
    base_phase = "phase0"
    for boundary, phase in table:
        if move_num >= boundary:
            base_phase = phase

    # 安全弁は phase1/phase2 のみ
    if base_phase in ("phase1", "phase2") and current_lead is not None:
        base_target_max = None
        if target_overrides is not None and base_phase in target_overrides:
            _, base_target_max = target_overrides[base_phase]
        else:
            targets = JIGO_DECEPTION_TARGETS.get((board_size, base_phase))
            if targets is None:
                targets = JIGO_DECEPTION_TARGETS.get((19, base_phase))
            if targets is not None:
                _, base_target_max = targets
        if base_target_max is not None:
            if current_lead > base_target_max + JIGO_DECEPTION_SAFETY_OVERSHOOT:
                return "phase3"
            if current_lead < base_target_max - JIGO_DECEPTION_SAFETY_OVERSHOOT:
                return "phase3"

    return base_phase


# key_prefix ごとの「設定キー欠落時」フォールバック target（target_max は +1.0 で自動）
_JIGO_PATH_TARGET_DEFAULTS = {
    "jigo_deception_13": {"phase1": -2.0, "phase2": -1.0},
    "jigo9":             {"phase1": -1.5, "phase2": -0.5},
}


def _jigo_resolve_path_overrides(phase, default_target, default_target_max, settings,
                                 key_prefix="jigo_deception_13"):
    """deception 有効時、Phase 1/2 で eff_target/eff_target_max を
    settings (スライダー値) に置換して返す。盤面別に key_prefix で切替。

    Phase 0/3 は default をそのまま返す（既存挙動）。
    target_max は target + 1.0 で自動算出（1.0 目幅維持）。

    Args:
        phase: "phase0" | "phase1" | "phase2" | "phase3"
        default_target: phase0/phase3 用フォールバック値
        default_target_max: phase0/phase3 用フォールバック値
        settings: Strategy.settings 相当の dict-like
        key_prefix: "jigo_deception_13"（13路）/ "jigo9"（9路）

    Returns:
        (eff_target, eff_target_max)
    """
    fallbacks = _JIGO_PATH_TARGET_DEFAULTS.get(key_prefix)
    if fallbacks is None:
        raise KeyError(
            f"_jigo_resolve_path_overrides: unknown key_prefix {key_prefix!r}. "
            f"Valid: {list(_JIGO_PATH_TARGET_DEFAULTS)}"
        )
    if phase == "phase1":
        t = settings.get(f"{key_prefix}_phase1_target", fallbacks["phase1"])
        return t, t + 1.0
    if phase == "phase2":
        t = settings.get(f"{key_prefix}_phase2_target", fallbacks["phase2"])
        return t, t + 1.0
    return default_target, default_target_max


def _jigo_compute_effective_max_loss(
    current_lead, target_score_max, base_max_loss,
    large_lead_delta, large_lead_max_loss, board_size,
):
    """current_lead が target_score_max + large_lead_delta を超えた場合のみ max_loss を緩和する。

    緩和発動しない場合・large_lead_max_loss が base より小さい場合は base_max_loss を返す。
    board_size は呼び出し側互換のため残す（盤面別の特別扱いは廃止）。
    """
    threshold = target_score_max + large_lead_delta
    if current_lead < threshold:
        return base_max_loss
    return max(base_max_loss, large_lead_max_loss)


def _pick_target_closest_with_epsilon(candidates, target, epsilon):
    """target に近い候補群を同点扱いし、humanPolicy 重みで選択する。

    - epsilon <= 0 または候補1個 → argmin と同じ手を返す（band[0]）
    - candidates 空 → None
    - バンド内 hp 全ゼロ → argmin 決定的選択（safety net）
    """
    if not candidates:
        return None
    diffs = [(c, abs(c["score"] - target)) for c in candidates]
    min_diff = min(d for _, d in diffs)
    band = [c for c, d in diffs if d <= min_diff + epsilon]
    if epsilon <= 0 or len(band) <= 1:
        return band[0]
    total_hp = sum(c["hp"] for c in band)
    if total_hp <= 0:
        return min(band, key=lambda c: abs(c["score"] - target))
    weighted = [(c, c["hp"]) for c in band]
    return weighted_selection_without_replacement(weighted, 1)[0][0]


def _jigo_select_move(candidates, current_lead, target_score, target_score_max, mode, epsilon=0.0):
    """現在リード × Mode × ε で着手を選択。
    - 分岐1: current_lead < target_score → target 近傍 ε バンド + humanPolicy 重み
    - 分岐2: in_range & natural → humanPolicy 重み単体（ε 無視）
    - 分岐3: in_range & maintain → target 近傍 ε バンド + humanPolicy 重み
    - 分岐4: lead > target_max → argmin(|score-target|) 決定的（ε 無視、削り意図を保つ）

    in_range かつ未知 mode は ValueError。
    """
    # 分岐1: 負け〜互角
    if current_lead < target_score:
        return _pick_target_closest_with_epsilon(candidates, target_score, epsilon)

    # 分岐4: 圧勝（ε 無視、鋭手除外後の決定的選択）
    if current_lead > target_score_max:
        return min(candidates, key=lambda c: abs(c["score"] - target_score))

    # in_range 確定後の mode 分岐
    if mode == "natural":
        # 分岐2: humanPolicy 重み単体（ε 無視）
        weighted = [(c, c["hp"]) for c in candidates]
        selected = weighted_selection_without_replacement(weighted, 1)[0]
        return selected[0]
    if mode == "maintain":
        # 分岐3: target 近傍 ε バンド + humanPolicy 重み
        return _pick_target_closest_with_epsilon(candidates, target_score, epsilon)

    raise ValueError(f"unknown jigo_mode: {mode!r}")


@register_strategy(AI_JIGO)
class JigoStrategy(AIStrategy):
    """Jigo strategy - target を狙いつつ大差時も人間らしさを維持する戦略。

    ロジック:
        1. Stage 1 (humanSL 9段固定) で humanPolicy を取得
        2. Stage 2 (clean) で正確な scoreLead を取得
        3. loss <= max_loss_per_move AND hp >= min_human_policy でフィルタ
        4. current_lead × jigo_mode で選択ロジック分岐
        5. 候補ゼロ時は段階緩和 → 最終的に KataGo 最善手へフォールバック
    """

    # サブクラスで特定設定を強制無効化するための上書きマップ（基底は空）
    FORCED_SETTINGS = {}

    def _jigo_get(self, key, default):
        """FORCED_SETTINGS にあればその値、なければ self.settings.get(key, default)。"""
        if key in self.FORCED_SETTINGS:
            return self.FORCED_SETTINGS[key]
        return self.settings.get(key, default)

    def generate_move(self) -> Tuple[Move, str]:
        import time
        self.last_decision_info = {
            "rank_used": None,
            "selected_hp": None,
            "selected_score": None,
            "filter_relaxed": False,  # bool, not None — absence means "no fallback", not "unknown"
            "score_lead": None,
            "score_lead_biased": False,  # 旧: Stage2失敗でStage1(biased)を使った印。フォールバックを最善手に変えた2026-08-11以降は常にFalse（batch_eval互換のため残置）
        }
        self.game.katrain.log(f"[JigoStrategy] Starting move generation", OUTPUT_DEBUG)
        self.wait_for_analysis()

        # ---- 設定読み込み ----
        target_score     = self.settings.get("target_score", 0.5)
        target_score_max = self.settings.get("target_score_max", 10.0)
        max_loss         = self.settings.get("max_loss_per_move", 5.6)
        min_hp           = self.settings.get("min_human_policy", 0.02)
        mode             = self.settings.get("jigo_mode", "natural")
        base_profile     = self._jigo_get("human_profile", "rank_9d")
        dynamic_rank     = self._jigo_get("jigo_dynamic_rank", False)
        large_lead_delta    = self._jigo_get("jigo_large_lead_delta", 5.0)
        large_lead_max_loss = self.settings.get("jigo_large_lead_max_loss", 8.0)
        equivalent_epsilon  = self._jigo_get("jigo_equivalent_epsilon", 0.5)
        deception_enabled = self.settings.get("jigo_deception", False)
        self.game.katrain.log(
            f"[JigoStrategy] Settings: target={target_score}, max={target_score_max}, "
            f"max_loss={max_loss}, min_hp={min_hp}, mode={mode}, "
            f"profile={base_profile}, dynamic_rank={dynamic_rank}, "
            f"large_lead_delta={large_lead_delta}, large_lead_max_loss={large_lead_max_loss}, "
            f"equivalent_epsilon={equivalent_epsilon}, deception={deception_enabled}",
            OUTPUT_DEBUG,
        )

        # ---- ヨセ段階の HumanStyle 9段委譲 ----
        # ヨセで target に合わせるための手抜きは相手から見て露骨なので、
        # 目差が target 以上になったら以降は素の9段として打つ。
        # 判定は Stage1/Stage2 の前に行い、目差は前手のキャッシュを使う（1手ラグ）。
        if self.settings.get("jigo_endgame_humanstyle", False):
            board_size_for_endgame = max(self.game.board_size)
            endgame_sticky = getattr(self.game, "_jigo_endgame_handoff", False)
            cached_lead = getattr(self.game, "_jigo_last_current_lead", None)
            endgame_threshold = _jigo_endgame_threshold(board_size_for_endgame, self.settings)
            if _jigo_endgame_handoff(
                board_size_for_endgame, self.cn.depth, cached_lead,
                target_score, self.settings, sticky=endgame_sticky,
            ):
                if endgame_sticky:
                    self.game.katrain.log(
                        "[JigoStrategy] Endgame handoff: sticky (already handed off) "
                        "→ HumanStyle rank_9d",
                        OUTPUT_DEBUG,
                    )
                else:
                    self.game.katrain.log(
                        f"[JigoStrategy] Endgame handoff: move={self.cn.depth} >= "
                        f"thr={endgame_threshold}, lead={cached_lead:.2f} >= "
                        f"target={target_score} → HumanStyle rank_9d",
                        OUTPUT_DEBUG,
                    )
                self.game._jigo_endgame_handoff = True
                self.last_decision_info.update({
                    "rank_used": "rank_9d",
                    "score_lead": cached_lead,
                    "endgame_handoff": True,
                })
                delegate = HumanStyleStrategy(
                    self.game, {"human_kyu_rank": -8, "modern_style": True}
                )
                move, thoughts = delegate.generate_move()
                return move, f"[Jigo→9d yose] {thoughts}"
            if self.cn.depth >= endgame_threshold:
                self.game.katrain.log(
                    f"[JigoStrategy] Endgame pending: move={self.cn.depth} >= "
                    f"thr={endgame_threshold} but lead={cached_lead} < target={target_score}",
                    OUTPUT_DEBUG,
                )

        # ---- Phase 解決（jigo_deception=True 時のみ有効値を上書き） ----
        eff_target = target_score
        eff_target_max = target_score_max
        eff_mode = mode
        eff_large_lead_delta = large_lead_delta
        phase = "phase0"
        if deception_enabled:
            # board_size は既存呼び出し規約に合わせ max(width, height) を採用
            board_size_for_phase = max(self.game.board_size)
            move_num = self.cn.depth
            last_lead = getattr(self.game, "_jigo_last_current_lead", None)

            # 13路盤限定: スライダー値で phase 境界と target_overrides を構築
            phase_table_override = None
            target_overrides = None
            if board_size_for_phase == 13:
                phase_table_override = [
                    (self.settings.get("jigo_deception_13_phase1_start", 17), "phase1"),
                    (self.settings.get("jigo_deception_13_phase2_start", 44), "phase2"),
                    (self.settings.get("jigo_deception_13_phase3_start", 83), "phase3"),
                ]
                _defaults_13 = _JIGO_PATH_TARGET_DEFAULTS["jigo_deception_13"]
                p1_target = self.settings.get("jigo_deception_13_phase1_target", _defaults_13["phase1"])
                p2_target = self.settings.get("jigo_deception_13_phase2_target", _defaults_13["phase2"])
                target_overrides = {
                    "phase1": (p1_target, p1_target + 1.0),
                    "phase2": (p2_target, p2_target + 1.0),
                }
            elif board_size_for_phase == 9:
                phase_table_override = [
                    (self.settings.get("jigo9_phase1_start", 6),  "phase1"),
                    (self.settings.get("jigo9_phase2_start", 16), "phase2"),
                    (self.settings.get("jigo9_phase3_start", 30), "phase3"),
                ]
                _defaults_9 = _JIGO_PATH_TARGET_DEFAULTS["jigo9"]
                p1_target = self.settings.get("jigo9_phase1_target", _defaults_9["phase1"])
                p2_target = self.settings.get("jigo9_phase2_target", _defaults_9["phase2"])
                target_overrides = {
                    "phase1": (p1_target, p1_target + 1.0),
                    "phase2": (p2_target, p2_target + 1.0),
                }

            phase = _jigo_resolve_phase(
                board_size_for_phase, move_num, last_lead,
                phase_table_override=phase_table_override,
                target_overrides=target_overrides,
            )

            # Phase 1/2 の eff_target/eff_target_max を決定
            if board_size_for_phase == 13:
                eff_target, eff_target_max = _jigo_resolve_path_overrides(
                    phase, target_score, target_score_max, self.settings,
                    key_prefix="jigo_deception_13",
                )
            elif board_size_for_phase == 9:
                eff_target, eff_target_max = _jigo_resolve_path_overrides(
                    phase, target_score, target_score_max, self.settings,
                    key_prefix="jigo9",
                )
            else:
                overrides = JIGO_DECEPTION_TARGETS.get((board_size_for_phase, phase))
                if overrides is None:
                    overrides = JIGO_DECEPTION_TARGETS.get((19, phase))
                if overrides is not None:
                    eff_target, eff_target_max = overrides

            # Phase 1/2 中は mode を maintain に固定（natural だと in_range で target に寄らない）
            if phase in ("phase1", "phase2"):
                eff_mode = "maintain"
                # Phase 1/2 中は large_lead 緩和を無効化（小さい eff_target_max で誤発動を防ぐ）
                eff_large_lead_delta = float("inf")
            self.game.katrain.log(
                f"[JigoStrategy] Deception: move={move_num}, phase={phase}, "
                f"eff_target={eff_target}, eff_target_max={eff_target_max}, "
                f"eff_mode={eff_mode}, last_lead={last_lead}, "
                f"board={board_size_for_phase}, sliders={target_overrides is not None}",
                OUTPUT_DEBUG,
            )

        sign = self.cn.player_sign(self.cn.next_player)
        engine = self.game.engines[self.cn.player]

        # ---- Stage 1 用 humanSL rank 決定 ----
        # キャッシュは self.game に保存（strategy インスタンスは毎手破棄されるため）
        last_lead = getattr(self.game, "_jigo_last_current_lead", None)
        if dynamic_rank and last_lead is not None:
            delta_1 = self.settings.get("jigo_rank_delta_1", 5)
            delta_2 = self.settings.get("jigo_rank_delta_2", 15)
            human_profile = _select_rank_by_lead(
                last_lead, eff_target_max, base_profile,
                delta_1=delta_1, delta_2=delta_2,
            )
            if human_profile != base_profile:
                self.game.katrain.log(
                    f"[JigoStrategy] Dynamic rank: base={base_profile}, "
                    f"last_lead={last_lead:.2f}, "
                    f"delta={last_lead - eff_target_max:.2f} → {human_profile} "
                    f"(delta_1={delta_1}, delta_2={delta_2})",
                    OUTPUT_DEBUG,
                )
        else:
            human_profile = base_profile
        stage1_override = {
            "humanSLProfile": human_profile,
            "ignorePreRootHistory": False,
        }
        self.last_decision_info["rank_used"] = human_profile
        stage1_analysis = None
        stage1_error = False

        def _set_stage1(a, partial):
            nonlocal stage1_analysis
            if not partial:
                stage1_analysis = a

        def _err_stage1(a):
            nonlocal stage1_error
            stage1_error = True
            self.game.katrain.log(f"[JigoStrategy] Stage1 error: {a}", OUTPUT_ERROR)

        # Stage1 は humanPolicy（root NN の出力＝visits 非依存・run 間分散のみ）の取得専用
        # なので 1visit で撃つ。visits は**引数で**渡す＝extra_settings の maxVisits は
        # top-level に負けて効かない（旧実装はここが dead キーで実際は config max_visits
        # ＝1000visits の humanSL 探索を毎手待っていた。実測 2026-08-11・13路ウォームで
        # 0.14〜0.27 秒/手）。1visit の moveInfos はほぼ空になるため、Stage2 失敗時の
        # フォールバックは Stage1 moveInfos ではなく KataGo 最善手（下記）
        engine.request_analysis(
            self.cn, callback=_set_stage1, error_callback=_err_stage1,
            priority=PRIORITY_EXTRA_AI_QUERY, include_policy=True,
            visits=1,
            extra_settings=stage1_override,
        )
        while not (stage1_error or stage1_analysis):
            self.raise_if_discarded()
            time.sleep(0.01)
            engine.check_alive(exception_if_dead=True)

        if stage1_error or not stage1_analysis or "humanPolicy" not in stage1_analysis:
            self.game.katrain.log(
                "[JigoStrategy] Stage1 failed, falling back to KataGo top move", OUTPUT_DEBUG
            )
            candidate_moves = self.cn.candidate_moves
            if not candidate_moves:
                return Move(None, player=self.cn.next_player), "Stage1 failed, no candidates"
            top = Move.from_gtp(candidate_moves[0]["move"], player=self.cn.next_player)
            return top, "Stage1 failed — using KataGo top move"

        human_policy = stage1_analysis["humanPolicy"]
        self.game.katrain.log(
            f"[JigoStrategy] Stage1 query complete (humanPolicy len={len(human_policy)})",
            OUTPUT_DEBUG,
        )

        # ---- 星打ち強制（19路盤・序盤のみ。黒=三連星 / 白=2連星） ----
        if self.settings.get("jigo_force_sanrensei", False) and \
                self.game.board_size[0] == 19 and self.game.board_size[1] == 19:
            n_star = 3 if self.cn.next_player == "B" else 2
            target_stars = _compute_star_opening_targets(
                self.game.board_size, self.game.stones, self.cn.next_player, n_star
            )
            if target_stars:
                coords = _select_star_target(target_stars, human_policy, self.game.board_size)
                aimove = Move(coords, player=self.cn.next_player)
                self.game.katrain.log(
                    f"[JigoStrategy] force_sanrensei: n={n_star}, "
                    f"targets={sorted(target_stars)}, chose={coords}",
                    OUTPUT_DEBUG,
                )
                return aimove, f"Jigo force star opening (n={n_star}): {aimove.gtp()}"

        # ---- Stage 2: クリーンクエリ（scoreLead 用） ----
        stage2_override = {
            "ignorePreRootHistory": False,
            "wideRootNoise": 0.0,
        }
        stage2_analysis = None
        stage2_error = False

        def _set_stage2(a, partial):
            nonlocal stage2_analysis
            if not partial:
                stage2_analysis = a

        def _err_stage2(a):
            nonlocal stage2_error
            stage2_error = True
            self.game.katrain.log(f"[JigoStrategy] Stage2 error: {a}", OUTPUT_ERROR)

        engine.request_analysis(
            self.cn, callback=_set_stage2, error_callback=_err_stage2,
            priority=PRIORITY_EXTRA_AI_QUERY, include_policy=False,
            extra_settings=stage2_override,
        )
        while not (stage2_error or stage2_analysis):
            self.raise_if_discarded()
            time.sleep(0.01)
            engine.check_alive(exception_if_dead=True)

        # Stage 2 失敗時は KataGo 最善手へフォールバック（Stage1 失敗時と同じ形）。
        # 旧実装は Stage1（humanSL バイアス済み）の moveInfos で選択を続けていたが、
        # Stage1 を 1visit（humanPolicy 取得のみ）にしたため moveInfos の代替には
        # 使えない。稀なエンジンエラー経路なので最善手フェイルセーフに揃える
        if stage2_error or not stage2_analysis:
            self.game.katrain.log(
                "[JigoStrategy] Stage2 failed, falling back to KataGo top move", OUTPUT_DEBUG
            )
            candidate_moves = self.cn.candidate_moves
            if not candidate_moves:
                return Move(None, player=self.cn.next_player), "Stage2 failed, no candidates"
            top = Move.from_gtp(candidate_moves[0]["move"], player=self.cn.next_player)
            return top, "Stage2 failed — using KataGo top move"
        score_analysis = stage2_analysis
        move_infos = score_analysis.get("moveInfos", [])
        if not move_infos:
            self.game.katrain.log("[JigoStrategy] No moveInfos, passing", OUTPUT_DEBUG)
            return Move(None, player=self.cn.next_player), "No moveInfos, passing"

        # current_lead を前倒し計算（effective max_loss 判定のため）
        current_lead = score_analysis.get("rootInfo", {}).get("scoreLead", 0) * sign

        # ---- 候補リスト構築（すべて自分視点 = sign を掛けた値） ----
        scores_player = [mi.get("scoreLead", 0) * sign for mi in move_infos]
        best_score = max(scores_player)  # 自分視点の最善スコア

        # Stage 1 のhumanPolicy をフラット配列から gtp → value のルックアップに変換
        bx, by = self.game.board_size
        def _hp_for_gtp(gtp):
            if gtp == "pass":
                return human_policy[-1] if len(human_policy) > bx * by else 0.0
            try:
                m = Move.from_gtp(gtp, player=self.cn.next_player)
                if m.coords is None:
                    return 0.0
                x, y = m.coords
                idx = (by - y - 1) * bx + x
                return human_policy[idx] if 0 <= idx < len(human_policy) else 0.0
            except Exception:
                return 0.0

        candidates = []
        for mi, score in zip(move_infos, scores_player):
            gtp = mi.get("move", "")
            candidates.append({
                "move": gtp,
                "score": score,           # 自分視点
                "loss": best_score - score,
                "hp": _hp_for_gtp(gtp),
            })
        self.game.katrain.log(
            f"[JigoStrategy] Stage2 query complete ({len(candidates)} candidates, "
            f"best_score={best_score:.2f})", OUTPUT_DEBUG
        )

        # ---- 圧勝時の max_loss 動的緩和 ----
        board_size = max(self.game.board_size)
        effective_max_loss = _jigo_compute_effective_max_loss(
            current_lead=current_lead,
            target_score_max=eff_target_max,
            base_max_loss=max_loss,
            large_lead_delta=eff_large_lead_delta,
            large_lead_max_loss=large_lead_max_loss,
            board_size=board_size,
        )
        if effective_max_loss != max_loss:
            self.game.katrain.log(
                f"[JigoStrategy] Large lead expansion: lead={current_lead:.2f} ≥ "
                f"eff_target_max+{eff_large_lead_delta} = {eff_target_max + eff_large_lead_delta:.2f}, "
                f"max_loss: {max_loss} → {effective_max_loss}",
                OUTPUT_DEBUG,
            )

        # ---- フィルタ適用 ----
        filtered = _jigo_filter_candidates(candidates, effective_max_loss, min_hp)
        passed = len(filtered)
        self.game.katrain.log(
            f"[JigoStrategy] Filter: {len(candidates)} → {passed} passed "
            f"(loss<={effective_max_loss}, hp>={min_hp})", OUTPUT_DEBUG
        )

        # ---- フォールバック段階緩和 ----
        if not filtered:
            filtered, reason = _jigo_relax_filters(candidates, effective_max_loss, min_hp)
            self.last_decision_info["filter_relaxed"] = True
            self.game.katrain.log(
                f"[JigoStrategy] Fallback triggered: reason={reason}, {len(filtered)} candidates",
                OUTPUT_DEBUG
            )
            if reason == "safety_valve":
                self.game.katrain.log(
                    "[JigoStrategy] Safety valve: using KataGo top move", OUTPUT_ERROR
                )

        # ---- 現在リード & 選択分岐 ----
        in_range = eff_target <= current_lead <= eff_target_max
        self.game.katrain.log(
            f"[JigoStrategy] Mode: {eff_mode}, lead={current_lead:.2f}, in_range={in_range}",
            OUTPUT_DEBUG,
        )

        # ---- 鋭手除外（圧勝時のみ） ----
        if current_lead > eff_target_max:
            before_exclude = len(filtered)
            filtered = _jigo_exclude_sharp_moves(filtered, current_lead)
            self.game.katrain.log(
                f"[JigoStrategy] Sharp-move exclusion: {before_exclude} → {len(filtered)} "
                f"(lead={current_lead:.2f} > eff_target_max={eff_target_max})",
                OUTPUT_DEBUG,
            )

        pick = _jigo_select_move(filtered, current_lead, eff_target, eff_target_max, eff_mode, equivalent_epsilon)

        # ---- 結果 ----
        if pick["move"] == "pass":
            aimove = Move(None, player=self.cn.next_player)
        else:
            aimove = Move.from_gtp(pick["move"], player=self.cn.next_player)
        ai_thoughts = (
            f"Jigo (mode={eff_mode}, phase={phase}, lead={current_lead:.1f}): chose {pick['move']} "
            f"(loss={pick['loss']:.2f}, hp={pick['hp']:.3f}, score={pick['score']:.2f})"
        )
        self.game.katrain.log(
            f"[JigoStrategy] Selected: {pick['move']} "
            f"(loss={pick['loss']:.2f}, hp={pick['hp']:.3f}, score={pick['score']:.2f})",
            OUTPUT_DEBUG,
        )

        # ---- 選択情報を batch_eval から参照できるよう露出 ----
        self.last_decision_info.update({
            "selected_hp": pick["hp"],
            "selected_score": pick["score"],
            "score_lead": current_lead,
        })

        # ---- 次ターンの動的 rank 判定用にキャッシュ（game インスタンスに保存、新規ゲームで自動リセット） ----
        self.game._jigo_last_current_lead = current_lead

        return aimove, ai_thoughts


@register_strategy(AI_JIGO_9)
class Jigo9Strategy(JigoStrategy):
    """持碁（9路）専用モード。JigoStrategy を継承し generate_move を流用。

    9路に無関係な上級設定（human_profile / jigo_dynamic_rank /
    jigo_large_lead_delta / jigo_equivalent_epsilon）は FORCED_SETTINGS で
    無効化値に固定し、GUI 非表示・config 非格納のままコードで確実に無効化する。
    deception は generate_move の board_size==9 分岐で jigo9_* スライダーを読む。
    """

    FORCED_SETTINGS = {
        "jigo_equivalent_epsilon": 0.0,
        "jigo_large_lead_delta": float("inf"),  # large-lead 緩和を無効化
        "jigo_dynamic_rank": False,
        "human_profile": "rank_9d",
    }


# ===== 9路専用「一致率追随」戦略 ai:parity9 の純関数群 =====
# 設計: docs/superpowers/specs/2026-08-06-parity9-strategy-design.md

def parity9_match_tally(nodes, ai_player):
    """AI 最善手一致数を (mine, opp, counted) で返す。

    nodes は root を除く着手ノードの列（時系列）。呼び出し側は
    [n for n in cn.nodes_from_root if n.move and not n.is_root] で作る。

    一致判定は game_report（ai.py の ai_top_move_count）と同一式で、
    親局面の解析が完了していて candidate_moves[0] と着手 gtp が一致するか。
    判定できないノードは**両者とも列に入れない**。

    opp は mine と同じ長さの先頭部分だけを数える（同手数への切り揃え）。
    AI が白番のとき相手は常に1手多いので、切り揃えないと構造的に
    「差 >= 1」が成立しにくくなる。
    """
    seqs = {"B": [], "W": []}
    for n in nodes:
        parent = getattr(n, "parent", None)
        if not n.move or parent is None or not parent.analysis_complete:
            continue
        cands = parent.candidate_moves
        if not cands:
            continue
        seqs[n.player].append(cands[0]["move"] == n.move.gtp())
    mine_seq = seqs[ai_player]
    opp_seq = seqs["W" if ai_player == "B" else "B"]
    return sum(mine_seq), sum(opp_seq[: len(mine_seq)]), len(mine_seq)


# ヨセ判定で「未確定」とみなす ownership の絶対値の上限。スライダーにはしない
PARITY9_UNSETTLED_ABS = 0.5


def parity9_rate_gate(mine, opp, counted, target_rate):
    """外し解禁の判定を (open, eff_target, my_rate, opp_rate) で返す。

    目標は**絶対レート**（`parity9_target_rate`）のみ。`opp` はログ用で判定に
    使わない。

    **かつて `eff_target = max(target_rate, opp_rate)` にしていたのは誤り**。
    ユーザー要件は「相手が強すぎて**全体目標以下では勝てない場合**は相手と
    同率程度であれば超えてもよい」で、条件は「勝てない場合」であって「相手の
    一致率が高い場合」ではない。そして「勝てない」はすでに安全ゲート
    （着手後の勝率フロア）が処理しており、外せない手番では自動的にレートが
    上がって相手の水準へ寄る。相手のレートで目標を引き上げるのは二重適用で、
    実測（2026-08-08 実戦 game_20260808_224752・相手が 43〜54% 一致してくる
    接戦）では**30判断中5回**、安全性とは無関係にゲートを閉じるブレーキに
    なっていた。

    判定は「**この手も一致させたら**実効目標を超えるか」の先読み型:
    `(mine + 1) / (counted + 1) > eff_target`。counted=0 の初手でも
    1/1 = 1.0 > target で開くので、対局で最も外し賃の安い序盤を取りこぼさない。

    これは旧実装の一致数差ゲート（`mine - opp >= match_margin`）を置き換える。
    旧ゲートは 0-0 で必ず閉じるため白の初手が構造的に外せず、実測（校正局）では
    そこが**盤面で最も原資の多い局面**だった（0.5目以内に人間らしい代替7手、
    しかも最善手 F6 の humanPolicy 0.194 に対し D4 は 0.485＝9段の第一感は
    むしろ代替手のほう）。さらに相手が KataGo 最善手に一度も一致しない対局
    （実測: 校正局の人間は全手番 opp=0）では旧ゲートの追随目標が原理的に
    達成不能だった。

    `opp` は `parity9_match_tally` が mine と同じ手数に切り揃えた値なので、
    分母は両者とも `counted` でよい。
    """
    my_rate = (mine / counted) if counted else 0.0
    opp_rate = (opp / counted) if counted else 0.0
    projected = (mine + 1) / (counted + 1)
    return projected > target_rate, target_rate, my_rate, opp_rate


def parity9_is_endgame(depth, ownership, endgame_move, unsettled_max, unsettled_abs=PARITY9_UNSETTLED_ABS):
    """ヨセ段階に入ったか（手数閾値 AND 盤上の未確定度）。

    ownership が None（取れなかった）ときは手数だけでヨセ入りに倒す。
    AND のままだと「測れない＝永遠にヨセに入らない＝外し続ける」という
    危険側に倒れるため。
    """
    if depth < endgame_move:
        return False
    if ownership is None:
        return True
    unsettled = sum(1 for o in ownership if abs(o) < unsettled_abs)
    return unsettled <= unsettled_max


# 1visit の scoreLead は子局面の生の NN 評価1本で、相手の最善応手が探索されて
# いないぶん打つ側に楽観的に出る。候補に入れない（ai:tsumego の min_visits と
# 同じ理由）
PARITY9_MIN_VISITS = 10


def parity9_build_candidates(candidate_moves, player="B", min_visits=PARITY9_MIN_VISITS):
    """通常解析の candidate_moves から (candidates, n_searched) を返す。

    candidate_moves: `GameNode.candidate_moves`（order 昇順で [0] が KataGo 最善手）。
    candidates: [{"gtp", "loss", "visits", "wr"}]。`wr` は**打つ側視点**の
    着手後勝率（KataGo の winrate は常に黒視点なので白番は 1-wr に変換する）。
    取れなければ None。

    **humanPolicy はここでは載せない**。hp は Stage1（humanSL クエリ）が要るが、
    loss / wr / visits は通常解析だけで揃うので、先にこの3つで
    `parity9_has_admissible` を評価すれば「外す候補が無い手番では Stage1 を
    撃たない」という spec §4.1 の順序を保てる。hp は外すと決まってから
    呼び出し側が各要素に載せる。

    **プールを Stage2 の moveInfos ではなく通常解析から作る理由**: Stage2 は
    scoreLead をクリーンに保つため `wideRootNoise=0` で撃っており、9路ではその
    探索が1点に集中して非最善手が visit floor を越えられない（実測 2026-08-06・
    校正局 depth 25: 候補28手のうち visits>=10 は最善手1手だけ＝非最善候補ゼロ）。
    通常解析は `wideRootNoise=0.04`・同 visits で候補が広がり、humanSLProfile も
    付いていないのでスコアはクリーン。加えて `game_report` の一致判定
    （`candidate_moves[0]`）と同じ解析を見ることになるので、「外したつもりが
    一致していた」というズレが構造的に起きない。

    loss は `relativePointsLost`＝「最善手の代わりにこの手を打つと何目損か」で、
    `GameNode` 側で既に**打つ側視点に符号済み**（sign を掛けてはいけない）。
    基準が最善手であることは candidate_moves の定義そのものなので、Stage2 版に
    あった「基準の付け替え」も不要になった。

    min_visits 未満の手は候補に入れない。全部が未満ならフィルタを外す
    （解析が極端に浅い場合のフェイルセーフ＝候補ゼロにしない）。
    """
    searched = [d for d in candidate_moves if d.get("visits", 0) >= min_visits]
    n_searched = len(searched)
    working = searched if searched else list(candidate_moves)

    def wr_player(d):
        wr = d.get("winrate")
        if wr is None:
            return None
        return wr if player == "B" else 1.0 - wr

    candidates = [
        {
            "gtp": d["move"],
            # policy フォールバック分岐（analysis["moves"] が空）の dict には
            # relativePointsLost が無い。その場合の pointsLost は 0
            "loss": d.get("relativePointsLost", d.get("pointsLost", 0.0)),
            "visits": d.get("visits", 0),
            "wr": wr_player(d),
        }
        for d in working
    ]
    return candidates, n_searched


def parity9_has_admissible(candidates, best_gtp, cap, min_winrate):
    """humanPolicy を見ずに「外せる候補が在りうるか」を判定する。

    Stage1（humanSL）を撃つ前の足切り専用。ここを通ってから hp を載せて
    `parity9_select` に渡す。hp 下限で最終的に全滅することはあるが、その逆
    （ここで落として select なら通った）は起きない＝安全側の枝刈り。
    """
    return any(
        c["gtp"] != best_gtp and c["gtp"] != "pass"
        and c["loss"] <= cap
        and (c.get("wr") is None or c["wr"] >= min_winrate)
        for c in candidates
    )


def parity9_select(candidates, best_gtp, cap, min_hp, min_winrate=0.0, cost_slack=float("inf")):
    """予算内の非最善手から1手選ぶ。該当なしなら None。

    選択は**最安バンド内の humanPolicy 最大**: 予算内の候補のうち最も損失の
    小さい手から `cost_slack` 目以内に収まるものだけを対象に、その中で
    humanPolicy が最大の手を採る。

    `cost_slack` を入れた理由: 「予算内で humanPolicy 最大」だけだと**毎回
    予算を使い切る**（実測 2026-08-08・校正局: 上限5.0で12手外して合計21.2目。
    move 12 は 2.66目の B4 があるのに hp が高い 3.88目の E6 を採っていた）。
    ユーザー要件は「最善手の次にいいスコアの手」なので、コストが第1基準・
    人間らしさがバンド内のタイブレークになるのが正しい。実測では高価な外しは
    humanPolicy も低い（4〜5目の手は hp 1.5〜7.9%、1目未満の手は hp 37〜60%）
    ので、この順序にするとコストと不自然さが同時に下がる。

    `cost_slack=inf` で旧挙動（予算内で humanPolicy 最大）、0 で純粋に最安。

    candidates: [{"gtp": str, "loss": float, "hp": float, "wr": float|None}, ...]

    `min_winrate` は**着手後の勝率フロア**（打つ側視点）＝「次の一手で逆転され
    ないこと」の直接的な表現。候補の `winrate` は KataGo の探索値なので
    **相手の最善応手込み**であり、「この手を打った後で相手に最善で返されても
    まだこの勝率」を意味する。スコア予算（`lead - keep_margin`）では互角局面で
    必ず 0 になり序盤が構造的に外せない（実測: 校正局 move 2 は白の勝率 82% で
    盤面最安の外し 0.28目があるのに、リード 0.99目 < keep_margin 1.0 で
    予算 0 になり落ちていた）。`wr` が None（勝率が取れない）ならこの条件は
    課さない。

    pass を除外するのは、パスが対局終了に直結し area scoring のダメ処理と
    絡むため。最善手が pass なら呼び出し側が最善手（=pass）を打つ。
    humanPolicy 同着は損失が小さいほうを採る（第2キー -loss）。
    """
    pool = [
        c for c in candidates
        if c["gtp"] != best_gtp and c["gtp"] != "pass"
        and c["loss"] <= cap and c["hp"] >= min_hp
        and (c.get("wr") is None or c["wr"] >= min_winrate)
    ]
    if not pool:
        return None
    cheapest = min(c["loss"] for c in pool)
    band = [c for c in pool if c["loss"] <= cheapest + cost_slack]
    return max(band, key=lambda c: (c["hp"], -c["loss"]))


@register_strategy(AI_PARITY_9)
class Parity9Strategy(AIStrategy):
    """9路専用「一致率追随」戦略。

    相手の AI 最善手一致数を上回っている間だけ、リード連動の損失予算内で
    humanPolicy 最大の手へ外す。ヨセ以降は KataGo 最善手に固定する。

    ゲートは安い順に直列で、すべての分岐が「KataGo 最善手を打つ」に倒れる
    （フェイルセーフ = 外さない）。設計: 2026-08-06-parity9-strategy-design.md
    """

    def _log(self, msg):
        self.game.katrain.log(f"[Parity9Strategy] {msg}", OUTPUT_DEBUG)

    def _best_move(self, reason):
        """KataGo 最善手（無ければ policy 最上位 → pass）を返す。"""
        cands = self.cn.candidate_moves
        if cands:
            return Move.from_gtp(cands[0]["move"], player=self.cn.next_player), reason
        pol = self.cn.policy_ranking
        if pol:
            return pol[0][1], f"{reason} (policy fallback)"
        return Move(None, player=self.cn.next_player), f"{reason} (no candidates)"

    def _run_query(self, label, **kwargs):
        """追加クエリを1本撃って完了まで待つ。失敗時は None。"""
        analysis, error = None, False

        def on_result(a, partial_result):
            nonlocal analysis
            if not partial_result:
                analysis = a

        def on_error(a):
            nonlocal error
            error = True
            self.game.katrain.log(f"[Parity9Strategy] {label} error: {a}", OUTPUT_ERROR)

        engine = self.game.engines[self.cn.player]
        engine.request_analysis(
            self.cn,
            callback=on_result,
            error_callback=on_error,
            priority=PRIORITY_EXTRA_AI_QUERY,
            **kwargs,
        )
        while not (error or analysis):
            self.raise_if_discarded()
            time.sleep(0.01)
            engine.check_alive(exception_if_dead=True)
        return None if error else analysis

    def _human_policy_lookup(self, human_policy):
        """humanPolicy のフラット配列を gtp -> 値の関数に変換する。"""
        bx, by = self.game.board_size

        def lookup(gtp):
            if gtp == "pass":
                return human_policy[-1] if len(human_policy) > bx * by else 0.0
            try:
                move = Move.from_gtp(gtp)
            except Exception:
                return 0.0
            if move.coords is None:
                return 0.0
            x, y = move.coords
            idx = (by - 1 - y) * bx + x
            return human_policy[idx] if 0 <= idx < len(human_policy) else 0.0

        return lookup

    def generate_move(self) -> Tuple[Move, str]:
        self.wait_for_analysis()
        player = self.cn.next_player
        sign = 1 if player == "B" else -1

        # ---- ゲート1: 9路専用 ----
        if max(self.game.board_size) != 9:
            self.game.katrain.log(
                f"[Parity9Strategy] board size {self.game.board_size} is not 9x9; "
                f"this mode is 9x9-only, playing KataGo best move",
                OUTPUT_INFO,
            )
            return self._best_move("Parity9: not a 9x9 board, playing best move.")

        cands = self.cn.candidate_moves
        if not cands:
            return self._best_move("Parity9: no candidate moves.")
        best_gtp = cands[0]["move"]

        # ヨセで許す1手あたり損失（目）。0 以下でヨセは KataGo 最善手に固定
        yose_cap = float(self.settings.get("parity9_yose_max_loss", 0.1))
        in_yose = bool(getattr(self.game, "_parity9_endgame", False))

        # ---- ゲート2: ヨセ sticky（クエリ0本。固定運用のときだけ即 return）----
        # **ヨセを丸ごとロックしない**。長い9路の実戦ではヨセこそ外し賃が最も
        # 安い（実測 2026-08-08 実戦 game_20260808_224752・接戦局のヨセ15判断:
        # **13手に 0.5目以内の人間らしい代替手があり、9手には損失 0.05 以下の
        # 完全同値手が存在**。ダメ詰めや1目ヨセは手順が入れ替わっても目数が
        # 動かないため）。この局ではヨセロックが 31判断中16手＝52% を最善手に
        # 固定しており、一致率が下がらない最大の原因だった。
        # 以前「ヨセに無料の在庫はない」と結論したのは、校正局（38手で終わり
        # ヨセが4手しかない）だけを見た過剰一般化。
        # `yose_cap` を極小に保てば「ヨセを間違えない」要件は満たす（目数を
        # ほぼ落とさない）。0 にすれば従来どおりの完全固定。
        if in_yose and yose_cap <= 0.0:
            self._log("Endgame: sticky (locked, yose_cap=0) -> best move")
            return self._best_move("Parity9: endgame (sticky), playing best move.")

        # ---- ゲート3: 一致率（クエリ0本）----
        target_rate = float(self.settings.get("parity9_target_rate", 0.4))
        nodes = [n for n in self.cn.nodes_from_root if n.move and not n.is_root]
        mine, opp, counted = parity9_match_tally(nodes, player)
        gate_open, eff_target, my_rate, opp_rate = parity9_rate_gate(
            mine, opp, counted, target_rate
        )
        self._log(
            f"Rate: mine={mine}/{counted} ({my_rate:.0%}) opp={opp}/{counted} ({opp_rate:.0%}) "
            f"target={target_rate:.0%} eff={eff_target:.0%}"
        )
        if not gate_open:
            self._log("Rate: gate closed -> best move")
            return self._best_move(
                f"Parity9: rate gate closed (mine={mine}/{counted}, "
                f"eff target {eff_target:.0%}), playing best move."
            )

        # ---- Stage2: クリーンクエリ（正確な scoreLead + ownership）----
        # ownership=True を明示するのは、ユーザーのローカル設定が
        # _enable_ownership=false でも未確定度を測れるようにするため
        # maxVisits は extra_settings に置いても効かない: engine.request_analysis は
        # クエリのトップレベル maxVisits を visits 引数（既定 config["max_visits"]）
        # から入れ、extra_settings は overrideSettings にしか入らずトップレベルが
        # 優先される（実測 2026-08-06）。実際の visits は config["max_visits"]（1000）
        stage2 = self._run_query(
            "Stage2",
            include_policy=False,
            ownership=True,
            extra_settings={
                "ignorePreRootHistory": False,
                "wideRootNoise": 0.0,
            },
        )
        if not stage2 or not stage2.get("moveInfos"):
            self._log("Stage2 unavailable -> best move")
            return self._best_move("Parity9: Stage2 unavailable, playing best move.")

        # ---- ゲート4: ヨセ判定 ----
        endgame_move = int(self.settings.get("parity9_endgame_move", 30))
        unsettled_max = int(self.settings.get("parity9_unsettled_max", 8))
        ownership = stage2.get("ownership")
        n_unsettled = (
            None if ownership is None
            else sum(1 for o in ownership if abs(o) < PARITY9_UNSETTLED_ABS)
        )
        if in_yose or parity9_is_endgame(self.cn.depth, ownership, endgame_move, unsettled_max):
            if not in_yose:
                self.game._parity9_endgame = True  # sticky
            in_yose = True
            self._log(
                f"Endgame: depth={self.cn.depth} thr={endgame_move} "
                f"unsettled={n_unsettled} max={unsettled_max} -> yose "
                f"(cap -> {yose_cap:.2f})"
            )
        else:
            self._log(
                f"Endgame: depth={self.cn.depth} thr={endgame_move} "
                f"unsettled={n_unsettled} max={unsettled_max} -> not yet"
            )

        # ---- ゲート5: 安全性（着手後の勝率フロア）----
        # 安全ゲートは**着手後の勝率フロアただ1つ**。かつてここには
        # スコア予算 `max(0, lead - keep_margin)` があったが、`scoreLead` は
        # komi 込みなので「lead > 0」は「勝率 > 50%」と同義で、**9路 komi 7 の
        # 黒は開始時点で lead が負**（実測 2026-08-08 実戦ログ
        # game_20260808_221839: 黒番の depth 0〜8 で lead -0.22〜-0.04）。
        # 予算が 0 で早期 return するため序盤5手が問答無用で最善手に固定され、
        # しかも勝率フロアが一度も評価されないまま「no budget」とログに出ていた
        # （白番では move 2 の lead +0.99 で通っていた＝黒白で非対称）。
        # 候補の `winrate` は探索値＝相手の最善応手込みなので、「この手を打って
        # 最善で返されてもまだこの勝率」＝ユーザー要件「次の一手で確実に
        # 逆転されない」をそのまま表現する。スコア予算はこれと冗長なうえ、
        # 上記の非対称を持ち込むだけなので撤去した（`parity9_keep_margin` 削除）。
        max_loss = float(self.settings.get("parity9_max_loss_per_move", 5.0))
        min_wr = float(self.settings.get("parity9_min_winrate", 0.7))
        min_hp = float(self.settings.get("parity9_min_human_policy", 0.005))
        slack = float(self.settings.get("parity9_cost_slack", 0.5))
        # ヨセでは cap を yose_cap まで絞る（同値手の順序入れ替えだけを許す）
        cap = min(max_loss, yose_cap) if in_yose else max_loss
        lead = stage2.get("rootInfo", {}).get("scoreLead", 0.0) * sign
        root_wr = stage2.get("rootInfo", {}).get("winrate")
        if root_wr is not None:
            root_wr = root_wr if player == "B" else 1.0 - root_wr

        # プールは Stage2 ではなく**通常解析**（cands）から作る。Stage2 の
        # wideRootNoise=0 は探索を1点に集中させ非最善候補を消してしまうため
        # （理由の詳細は parity9_build_candidates の docstring）。Stage2 は
        # lead・root 勝率・ownership の精度のためだけに使う
        candidates, n_searched = parity9_build_candidates(cands, player=player)
        self._log(
            f"Safety: lead={lead:.2f} root_wr="
            f"{'n/a' if root_wr is None else f'{root_wr:.1%}'} "
            f"min_wr={min_wr:.0%} cap={cap:.2f} pool={len(cands)} searched={n_searched}"
        )
        if not parity9_has_admissible(candidates, best_gtp, cap, min_wr):
            non_best = [c for c in candidates if c["gtp"] not in (best_gtp, "pass")]
            self._log(
                f"No admissible candidate (pre-hp): non_best={len(non_best)} "
                f"min_loss={min((c['loss'] for c in non_best), default=float('nan')):.2f} "
                f"max_wr={max((c['wr'] for c in non_best if c['wr'] is not None), default=float('nan')):.3f}"
            )
            return self._best_move(
                f"Parity9: no safe deviation (lead={lead:.2f}), playing best move."
            )

        # ---- Stage1: humanSL 9段（外すと決まってから撃つ）----
        # maxVisits は同じ理由でここでも無効（上の Stage2 コメント参照）。実際の
        # visits は config["max_visits"]（1000）
        stage1 = self._run_query(
            "Stage1",
            include_policy=True,
            extra_settings={
                "humanSLProfile": "rank_9d",
                "ignorePreRootHistory": False,
            },
        )
        if not stage1 or "humanPolicy" not in stage1:
            self._log("Stage1 unavailable -> best move")
            return self._best_move("Parity9: Stage1 unavailable, playing best move.")
        hp_for_gtp = self._human_policy_lookup(stage1["humanPolicy"])

        # ---- 選択 ----
        # 候補は既にゲート5で構築済み。ここで humanPolicy だけを載せる
        for c in candidates:
            c["hp"] = hp_for_gtp(c["gtp"])
        chosen = parity9_select(candidates, best_gtp, cap, min_hp, min_wr, slack)
        if chosen is None:
            non_best = [c for c in candidates if c["gtp"] not in (best_gtp, "pass")]
            self._log(
                f"No deviation candidate: cap={cap:.2f} min_hp={min_hp} min_wr={min_wr} "
                f"pool={len(cands)} searched={n_searched} non_best={len(non_best)} "
                f"min_loss={min((c['loss'] for c in non_best), default=float('nan')):.2f} "
                f"max_hp={max((c['hp'] for c in non_best), default=0.0):.4f} "
                f"max_wr={max((c['wr'] for c in non_best if c['wr'] is not None), default=float('nan')):.3f}"
            )
            return self._best_move("Parity9: no deviation candidate, playing best move.")

        wr_txt = "n/a" if chosen["wr"] is None else f"{chosen['wr']:.1%}"
        self._log(
            f"Deviate: played {chosen['gtp']} (loss={chosen['loss']:.2f}, "
            f"hp={chosen['hp']:.4f}, wr={wr_txt}) instead of {best_gtp}"
        )
        return (
            Move.from_gtp(chosen["gtp"], player=player),
            f"Parity9: deviated to {chosen['gtp']} (loss {chosen['loss']:.2f}, "
            f"hp {chosen['hp']:.1%}, wr {wr_txt}) instead of {best_gtp}; "
            f"rate mine={mine}/{counted} vs eff target {eff_target:.0%}, "
            f"lead={lead:.2f}.",
        )


# ===== 「難解」戦略 ai:enigma9（9路）/ ai:enigma13（13路）の純関数群 =====
# 設計: docs/superpowers/specs/2026-08-10-enigma9-strategy-design.md（追記2 = 13路版）
# 定数・純関数の ENIGMA9_ / enigma9_ プレフィックスは初出（9路版）の歴史的な名前で、
# 盤サイズ非依存＝Enigma13Strategy とそのまま共有する
#
# 「難解さ」の中心尺度は E（期待お仕置き）＝候補手を打った後の局面で、相手が
# humanSL 9段の直感分布どおりに応手したときに落とす目数の期待値。ユーザー要件の
# 2案（(a) humanPolicy が低い高スコア手 / (b) 相手の十分な応手の humanPolicy が
# 低くなる手）はそれぞれ own_rare / reply_rare の加点項として E と同じ目数
# スケールで合算し、自分の損失を引いた正味で KataGo 最善手と比較する。

ENIGMA9_SHORTLIST = 8              # E スコアリングにかける候補数（最善手込み）
ENIGMA9_CHILD_VISITS = 500         # 応手テーブル用の子局面クリーン解析 visits
ENIGMA9_HP_CHILD_VISITS = 8        # 子局面 humanPolicy 取得 visits（root NN 出力なので少なくてよい）
ENIGMA9_HUMAN_PROFILE = "rank_9d"  # 相手の直感のモデル（humanSLProfile）
ENIGMA9_POOL_MIN_VISITS = 1        # プールに入れる最小 visits（下記「二段の漏斗」参照）
ENIGMA9_TRUSTED_VISITS = 10        # 生の loss をそのまま信用してよい visits（PARITY9_MIN_VISITS と同値）
ENIGMA9_REPLY_REF_MIN_VISITS = 10  # 応手損失の基準（最善応手）に要求する visits
ENIGMA9_REPLY_MIN_VISITS = 2       # E に算入する応手の最小 visits
ENIGMA9_PUNISH_CAP = 8.0           # 1応手の損失を E に算入する上限（目）
ENIGMA9_ADEQUATE_LOSS = 0.3        # この損失以下の応手は「十分な応手」（見つけやすさの対象）
ENIGMA9_HP_BOOK = 0.25             # これ以上の humanPolicy は「本に載っている手」＝意外さ 0
# 難解＋（Enigma13PlusStrategy）の ΔE 床（spec 追記12・2026-09-02）。外し候補は「最善手より E を
# これ以上多く買う」か「vloss がこれ以下」のどちらか。実測 13路7局・外し200手: ΔE<0.2 の外し 20 手が
# 合計 29.6 目を払って realized gain −0.52＝rarity だけで払った外し。0.3 は序盤の安い外し
# （vloss 0.04〜0.18）を残す境目
ENIGMA9_MIN_DELTA_E = 0.2
ENIGMA9_CHEAP_LOSS = 0.3
# 難解＋の自然な手への差し替え（spec 2026-12-17-enigma-best-reduction-design.md §7）
ENIGMA9_NATURAL_TRAP_E = 0.5       # 最善手の E がこれ未満なら「罠でない」＝自然な手へ替えても失う罠が無い（目）
ENIGMA9_NATURAL_MIN_HP = 0.10      # 替える先に要る 9段 humanPolicy の下限の既定
# 自然な手への差し替えの歯止め（序盤・中盤・ヨセ・勝勢に共通）: 最善手の 9段 humanPolicy がこれ以上＝9段がほぼ必ず打つ手（受けなど）の手番は替えない。
# 13路の自己対局 48 局の発動 107 回のうち 27 回が、70% 以上の手を（1 回を除いて）20% 未満の手へ替える不自然な手抜きだった（spec §7）。
# 勝勢の差し替えでも 60 場面中 6 で同じ形（例 86% → 12%）が出たので全部に掛ける（spec §8）
ENIGMA9_NATURAL_FORCED_HP = 0.70
ENIGMA9_WINNING_NATURAL_LOSS = 2.0  # 勝勢の差し替え（`winning_natural_lead`・既定 OFF）で許す損の既定（目・spec §8）
ENIGMA9_NATURAL_OPENING_PROBES = 4 # 序盤で損を検証する候補数（humanPolicy の高い順・最善手を除く）
# 難解＋の罠探索の拡張（spec 追記12-2・2026-09-02）: 子局面プローブの挑戦者を「安い順の7手」に加えて
# 残りの admissible 候補から loss の範囲で等間隔にこの本数だけ足す。実測 13路7局: 候補が8手を超える
# 118手番でプローブした挑戦者の最大 loss は cap の 0.38 倍（中央値）＝高い帯を見ていなかったが、
# probe 済み1502候補で E>=2 の割合は loss<0.3 で 6%・4目超で 21%（corr(E, vloss)=+0.24）＝大きい罠は
# 高い帯に多い。0 で従来の8手（ビット同一）
ENIGMA9_PROBE_EXTRA = 4
ENIGMA9_W_REPLY_RARE = 1.0         # 十分な応手の見つけにくさの重み（目相当）
ENIGMA9_W_OWN_RARE = 1.0           # 自手の意外さの重み（目相当）
ENIGMA9_OWN_RARE_FIND_FADE = 0.85  # own_rare の「応手自明」減衰が始まる find_hp（`enigma9_own_rare_find_gate`）
ENIGMA9_MIN_BUDGET = 0.05          # ヨセの余剰予算がこれ以下なら外さない（目）
# 盤面監視モードのヨセで判定クエリ（Probe）を省ける余裕（目）。cap の式
# min(max_loss, lead - target) が max_loss 側で飽和していることを、通常解析 root の
# lead（wideRootNoise=0.04）で判断するためのマージン（`enigma9_yose_probe_skippable`）
ENIGMA9_FAST_YOSE_MARGIN = 0.5
ENIGMA9_PONDER_REPLIES = 5         # 着手後に温める相手の応手数（humanSL 順 top-K・0 で無効・結果は捨てるだけ）
ENIGMA9_PONDER_WAVE2 = 2           # 子局面プローブ（wave2）まで温める応手数（humanSL 順の上位から）
ENIGMA9_PONDER_LANES = 3           # 先読みジョブの同時実行本数（root 2000v ≒ 1本。GPU は 4 本で飽和）
# aim_jigo（持碁〜2目以内の負けを狙うオプション）の狙い点。許容帯 [-2, 0]（持碁 >
# 2目以内の負け > それ超の負け）の中心 -1.0 を狙う: 9路 area scoring の整数コミ
# （komi 7 ⇒ 最終目差は偶数パリティ = 0 / ±2 / …）では -1 の両隣 0 と -2 がどちらも
# 許容帯、半目コミ（±0.5 / ±1.5 / …）でも両隣が帯の内側に落ちる＝パリティに依存せず
# 「勝ってしまう」「2目超で負ける」の両側から最も遠い唯一の狙い点。0 を狙うと
# 収束ノイズ（検証済み損失の ±0.3 程度）の上振れがそのまま勝ち（帯の外）になる
ENIGMA9_JIGO_TARGET = -1.0

# 局所性オプション（13/19路・9路にも既定 OFF で露出。spec 2026-08-25-enigma-locality-design.md）。own_rare（自手の
# 意外さ）を「相手の直前手／KataGo 最善手」の近傍でだけ満額買い、net の同点帯では最も
# アンカーに近い手を採る。stddev 0 = OFF（採用判断・解析条件とも従来とビット同一）
ENIGMA9_LOCALITY_STDDEV = 0.0      # 近さの σ（盤座標・ユークリッド）。0 で無効
ENIGMA9_LOCALITY_SLACK = 0.3       # 同点帯の幅（目相当）。stddev > 0 のときだけ効く

# 序盤の賭け罠（gamble）オプション（spec 2026-09-17-enigma-gamble-design.md）。窓（手数 <
# `<prefix>_gamble_until_move`）× ヨセ前 × 消費モードでない手番で、「E を最善手より明確に多く買い、
# 十分な応手が見つけにくく、正しく応じられても勝率フロアを割らない」挑戦者を net 比較を飛ばして打つ。
# until_move 0 = OFF（採用判断・解析条件とも従来とビット同一）
ENIGMA9_GAMBLE_MAX_FIND = ENIGMA9_HP_BOOK   # 十分な応手の hp 最大値がこれ以下＝正しい応手が「本の手」でない
ENIGMA9_GAMBLE_COST_WEIGHT = 0.5            # 資格のある罠どうしの順位づけ u = ΔE − これ × max(0, vloss)
ENIGMA9_GAMBLE_PROBE_EXTRA = 4              # 窓の中で保証する spread プローブ数（基底の安い順 7 手は高い帯を見ない）


# 捨て身の罠（overdraft）オプション（spec 2026-09-18-enigma-overdraft-design.md）。ヨセ前 × 勝勢の消費モード
# （cost_weight < 1）の手番で、リードの予算（lead − target）を超えて「正しく応じられたら最大
# `<prefix>_overdraft_deficit` 目の劣勢・引っかかれば勝勢のまま」の罠を net 比較を飛ばして打つ。
# deficit 0 = OFF（採用判断・解析条件とも従来とビット同一）。賭け罠（cost_weight >= 1 の手番）とは排他
ENIGMA9_OVERDRAFT_MAX_FIND = ENIGMA9_HP_BOOK   # 十分な応手の hp 最大値がこれ以下＝正しい応手が「本の手」でない
ENIGMA9_OVERDRAFT_CEILING_FACTOR = 1.5         # 1 手の損失の天井 = これ × large_lead_max_loss（+20 から 22 目捨てる手を塞ぐ）
ENIGMA9_OVERDRAFT_RAW_MARGIN = 1.5             # プローブ候補を選ぶ生 loss の帯の余裕（目）。生 loss は両側に外れる

# 劣勢演出の罠（underdog）オプション（spec 2026-11-17-enigma-underdog-design.md）。窓（手数 <
# `<prefix>_underdog_until_move`）× ヨセ前 × リードしている手番で、捨て身の罠と同じ資格（応じられた後の
# リードの帯・応手の見つけにくさ・引っかかった後のリード）に ΔE の下限を足した罠を net 比較を飛ばして打つ。
# 捨て身の罠との違いは (1) 手数の窓がある (2) 消費モードでない小差のリード（cost_weight >= 1）でも開く
# (3) 帯の上端が 0＝応じられたら必ず少し劣勢 (4) 1 手の損失の天井が large_lead_max_loss まで
# (5) 通常上限の内側の候補も資格を見る。窓（手数）の中は捨て身の罠を置き換える。
# until_move 0 = OFF（採用判断・解析条件とも従来とビット同一）
ENIGMA9_UNDERDOG_UPPER = 0.0               # 応じられた後のリードの上端（exclusive）＝必ずマイナスになる手だけ
ENIGMA9_UNDERDOG_MIN_FOOLED_LEAD = 1.0     # 引っかかった場合に残るリードの下限（目）
ENIGMA9_UNDERDOG_MIN_DELTA_E = 0.5         # 罠とみなす E の上積み（目）。最善手のほうが大きい罠の手番では打たない
ENIGMA9_UNDERDOG_CEILING_FACTOR = 1.0      # 1 手の損失の天井 = これ × large_lead_max_loss

# 序盤の劣勢（難解＋13/19路 `opening_deficit_until_move`・既定 OFF。spec 2026-12-19-enigma-opening-deficit-design.md）: 窓の中で 9段も打つ
# 損な手をわざと選び、劣勢の碁を作る（深さは `opening_deficit_stop` / `_limit`）。罠だけだと相手が間違えてリードが戻り劣勢にならない（19路 9 局中 1 局）
ENIGMA_DEFICIT_START = 4           # 窓の始まり（手数）。布石の最初の隅は損な自然な手が無い
ENIGMA_DEFICIT_PROBES = 10         # 子局面で検証する候補数（9段 humanPolicy の高い順・最善手を除く）
ENIGMA_DEFICIT_MIN_LOSS = 0.3      # 打つ手の損の下限と上限（検証済み・目）
ENIGMA_DEFICIT_MAX_LOSS = 15.0
ENIGMA_DEFICIT_MAX_LOSS_13 = 8.0    # 13路の上限（盤が小さく 1 目が重い。19路の 15 目を勝率の動きに合わせて縮めた）
ENIGMA_DEFICIT_MAX_LOSS_9 = 2.5     # 9路の上限（2026-12-22。9路は 2 目の劣勢で勝率が約 10% まで落ちる＝13路の縮尺をそのまま使えない）
ENIGMA_DEFICIT_E_WEIGHT = 0.5      # 順位 = 損 + これ × E（相手の期待損失）。損を優先し、同じくらいなら受けにくい手
ENIGMA_DEFICIT_BEST_TRAP_E = 2.0   # 最善手の E がこれ以上＝最善手が大きい罠の手番は見送る（中くらいの罠なら損な手を優先＝ユーザーの決定）
ENIGMA_DEFICIT_MIN_HP = 0.10       # 打つ手に要る 9段 humanPolicy
ENIGMA_DEFICIT_HARD_MIN_HP = 0.05  # 損に見合う難しい手（下の 3 条件）ならここまで許す
ENIGMA_DEFICIT_HARD_MAX_LOSS = 6.0 # 難しい手: 損はこれ以下（これを超える損は ENIGMA_DEFICIT_MIN_HP 以上の手だけ）
ENIGMA_DEFICIT_HARD_MAX_FIND = 0.5 # 難しい手: 正しい受けの 9段 humanPolicy の最大値がこれ以下
ENIGMA_DEFICIT_HARD_E_RATIO = 0.3  # 難しい手: E が max(0.5 目, 損 × これ, 最善手の E) 以上
# 歯止め: 最善手の 9段 humanPolicy が前者以上の手番では、後者未満の手を候補から外す（9段の多くが同じ手を打つ場面で
# 珍しい手を打つと不自然に見える）。前者が ENIGMA9_NATURAL_FORCED_HP 以上なら手番ごと見送る
ENIGMA_DEFICIT_CLEAR_HP = 0.50
ENIGMA_DEFICIT_CLEAR_MIN_HP = 0.15
# 難解度重み付きの選び方（レポート引き下げ ON のときだけ＝`enigma_deficit_pick(hard_mode=True)`・第2世代 Task 3・2026-12-21）:
# 受けやすい損な手で劣勢を作らない。実戦の在庫（deficit-swap-stock-*-real-20261220.json）で旧規則の 19路 60 手中 12・13路 144 手中 44 が
# find_hp >= 0.5（相手の 9段が 50% 以上で咎める手）、最善手の E >= 1 の罠を 0.7 倍未満に下げた手が 5・8 手あった
ENIGMA_DEFICIT_REPORT_KEEP_E = 1.0          # 最善手の E がこれ以上（< ENIGMA_DEFICIT_BEST_TRAP_E）の手番は罠を壊さない手だけ
ENIGMA_DEFICIT_REPORT_KEEP_E_RATIO = 0.70   # その手番の E の下限 = これ × 最善手の E
ENIGMA_DEFICIT_REPORT_KEEP_FIND = 0.35      # その手番の find_hp の上限 = max(これ, 最善手 + SLACK)
ENIGMA_DEFICIT_REPORT_KEEP_FIND_SLACK = 0.05
ENIGMA_DEFICIT_REPORT_EASY_FIND = 0.50      # find_hp がこれ以上の手は E >= EASY_E のときだけ（受けやすい甘い損手の追放）
ENIGMA_DEFICIT_REPORT_EASY_E = 1.5
ENIGMA_DEFICIT_REPORT_FIND_DISCOUNT = 0.70  # 順位 = 損 × (1 − これ × find_hp) + E_WEIGHT × E（同じ損なら相手が間違えやすい手）
ENIGMA_DEFICIT_REPORT_E_WEIGHT = 0.90
# 第3世代 Task B（spec 2026-12-21-enigma-plus-v3-competitive-lowering-design.md §4.1(b)）: レポート引き下げ ON（hard_mode）の
# 序盤の劣勢の hp の下限を下げ、3.5〜8 目の受けにくい手を候補に入れる（受けやすい手は hard_mode の find 条件と TRAP_KEEP が落とす）
ENIGMA_DEFICIT_REPORT_MIN_HP = 0.04         # 通常の下限（hard_mode=False は ENIGMA_DEFICIT_MIN_HP 0.10）
ENIGMA_DEFICIT_REPORT_HARD_MIN_HP = 0.025   # 難しい手の下限（同 ENIGMA_DEFICIT_HARD_MIN_HP 0.05）・損の上限は引数の max_loss（同 HARD_MAX_LOSS 6.0）
ENIGMA_DEFICIT_REPORT_CLEAR_MIN_HP = 0.04   # 最善手が 9段の本命（CLEAR_HP 以上）の手番の下限（同 CLEAR_MIN_HP 0.15・半強制帯は SEMI_FORCED_MIN_HP）
ENIGMA_DEFICIT_REPORT_HARD_E_RATIO = 0.20   # 難しい手に要る E >= これ × 損（同 HARD_E_RATIO 0.30）
# 第3世代 Task B（同 §4.1(a)）: レポート引き下げ ON・ヨセ前・持碁狙いでない手番で、正確度が目標に届いていないかリードが目標差を
# 超えている間は、序盤の劣勢と劣勢演出の罠の窓を設定の手数の後も閉じない（延長区間）。延長区間の序盤の劣勢は負けすぎないよう絞る
ENIGMA_DEFICIT_EXTEND_STOP = 2.0    # 延長区間の実効 stop = min(opening_deficit_stop, これ)
ENIGMA_DEFICIT_EXTEND_LIMIT = 3.0   # 延長区間の実効 limit = min(opening_deficit_limit, これ)
ENIGMA_DEFICIT_EXTEND_STOP_9 = 0.5   # 9路の延長区間（同上・2026-12-22）
ENIGMA_DEFICIT_EXTEND_LIMIT_9 = 1.5
# 最善手の差し替え（同 spec §8）: 窓の中で結局最善手を打つ手番だけ、受けにくさを落とさずに替えられる自然な手へ替える。
# 大きい罠どうしなら、リードが前者以上のとき損は後者まで（ユーザーの決定＝勝勢なら自然な罠で 10 目の損も可）、届かなければ 2 目まで
ENIGMA_DEFICIT_SWAP_WINNING_LEAD = 15.0
ENIGMA_DEFICIT_SWAP_WINNING_LOSS = 10.0
ENIGMA_DEFICIT_SWAP_LOSS = 2.0
ENIGMA_DEFICIT_SWAP_MAX_FIND = 0.25  # 替える先の罠の正しい受けを 9段が打つ割合の上限（ほかの罠の資格と同じ値）
ENIGMA_DEFICIT_SWAP_E_RATIO = 0.7    # 替える先の罠の E は最善手の E のこの割合以上（受けにくさを保つ＝ユーザーの条件）

# 難解＋13/19路の終局レポート引き下げ（`target_accuracy` / `surplus_trap_max_loss` / `forced_hp_guard`）。
# 既定値（0 / 0.0 / 0.7）では一切発火せず、従来とビット同一。
ENIGMA_REPORT_INJECT_MIN_HP = 0.05       # 0 visit の 9段候補を注入する humanPolicy 下限
ENIGMA_REPORT_INJECT_TOP_K = 4           # 1手番で注入する 9段候補の最大数
ENIGMA_REPORT_INJECT_TOP_K_WIDE = 6      # 余剰リードの罠が使える手番で余剰が下の値以上なら注入数をこれに広げる
ENIGMA_REPORT_INJECT_WIDE_SURPLUS = 6.0  # 注入を広げる余剰リード（リード − 確保ライン・目）
ENIGMA_REPORT_ABS_TRAP_E = 2.0           # ΔE 床の絶対罠免除（best_E が大きくてもこの E 以上なら残す）
ENIGMA_REPORT_ABS_TRAP_MAX_FIND = 0.25   # 絶対罠免除で許す正しい受けの find_hp 上限
ENIGMA_REPORT_SURPLUS_RESERVE = 10.0     # 余剰リードで重い罠を打つ際に残すリードの下限（目）
ENIGMA_REPORT_SURPLUS_RESERVE_13 = 6.0   # 13路の余剰リード確保下限（169/361 スケール・DEFICIT_MAX_LOSS_13 と同比率）
ENIGMA_REPORT_SURPLUS_RATE = 0.75        # ヨセ前の余剰リードから 1 手で使う割合（第2世代で 0.35 → 0.65、第3世代 Task A で 0.75）
ENIGMA_REPORT_SURPLUS_YOSE_RATE = 0.70   # ヨセの余剰リードから 1 手で使う割合（同 0.30 → 0.55 → 0.70）
# 第3世代 Task A（spec 2026-12-21-enigma-plus-v3-competitive-lowering-design.md §4.2）: 正確度が目標に届いていない間
# （need_acc_drop かつ持碁狙いでない）は、余剰リードの確保ラインを下げて終盤の 20〜30 目のリードを吐き出す
ENIGMA_REPORT_SURPLUS_LOW_RESERVE = 2.5     # 19路の低い確保ライン（通常は ENIGMA_REPORT_SURPLUS_RESERVE 10.0）
ENIGMA_REPORT_SURPLUS_LOW_RESERVE_13 = 1.5  # 13路の低い確保ライン（通常は ENIGMA_REPORT_SURPLUS_RESERVE_13 6.0）
ENIGMA_REPORT_SURPLUS_RESERVE_9 = 3.0       # 9路の余剰リード確保下限と低い確保ライン（2026-12-22）
ENIGMA_REPORT_SURPLUS_LOW_RESERVE_9 = 1.0
ENIGMA_REPORT_YOSE_LOW_TARGET = 1.0         # 同じ条件のヨセで、差し替え先の着手後リードに求める下限 = min(target, これ)
# 分岐 (1b)（余剰リードの受けにくい手・`enigma_report_fallback_pick`）: 大罠（E >= 1）が無い穏やかな中盤・ヨセでも、
# 罠を壊さず受けやすくない自然な手なら余剰リードの範囲で外す
ENIGMA_REPORT_SURPLUS_1B_MIN_HP = 0.04      # 自手の 9段 humanPolicy の下限（find <= ABS_TRAP_MAX_FIND なら SURPLUS_HARD_HP まで）
ENIGMA_REPORT_SURPLUS_1B_MAX_FIND = 0.45    # find_hp の上限（最善手が 0.5 以上なら min(0.5, 最善手の find_hp) まで）
ENIGMA_REPORT_SURPLUS_1B_SEMI_MAX_FIND = 0.40  # 同（最善手が半強制帯 [0.70, forced_hp_guard) の手番）
ENIGMA_REPORT_SURPLUS_MIN_CAP = 2.5      # 余剰リードの罠の 1 手の上限の下限（余剰がこれより少なければ余剰まで）
ENIGMA_REPORT_SURPLUS_DYN_SHARE = 0.25   # 超大差の引き上げ: 余剰のこの割合が surplus_trap_max_loss を超えたら上限を引き上げる
ENIGMA_REPORT_SURPLUS_DYN_MULT = 1.5     # 同: 引き上げの天井（surplus_trap_max_loss の倍率）
ENIGMA_REPORT_SURPLUS_PROBES = 6         # 通常上限 cap の外〜余剰リードの罠の上限の帯から追加で検証する手の最大数（第3世代 Task A で 4 から）
ENIGMA_REPORT_SURPLUS_PROBE_MARGIN = 1.0  # 追加検証の帯の上端の余裕（目・生 loss は外れるので広げる）
ENIGMA_REPORT_SURPLUS_MIN_HP = 0.10      # 余剰罠・不自然最善救済の通常 humanPolicy 下限
ENIGMA_REPORT_SURPLUS_HARD_HP = 0.025    # 余剰リードの罠の特例下限（受けにくい手: find <= ABS_TRAP_MAX_FIND）・追加プローブの hp 下限（第3世代 Task A で 0.05 から）
ENIGMA_REPORT_BRIDGE_HARD_HP = 0.05      # 橋渡し帯（0.5 <= best_E < 2.0）の特例下限（第3世代 Task A で SURPLUS_HARD_HP から切り離した旧値）
ENIGMA_REPORT_SURPLUS_MIN_E = 1.2        # 余剰罠に要求する最小 E（目）
ENIGMA_REPORT_SURPLUS_E_RATIO = 0.70     # 罠を壊さない: 最善手の E >= 0.5 なら差し替え先の E >= これ × best_E（頭打ちなし・全出口共通・2026-12-21 に 0.6 × min(best_E, 4.0) から）
ENIGMA_REPORT_EASY_FIND = 0.50           # 最善手が罠でない手番の差し替え先に許す find_hp の上限（受けやすい手へは替えない）
ENIGMA_REPORT_KEEP_FIND = 0.35           # 勝勢の差し替えで最善手が罠のとき、差し替え先に許す find_hp（max(これ, 最善手の find_hp + 下の値)）
ENIGMA_REPORT_KEEP_FIND_SLACK = 0.05
ENIGMA_REPORT_ACC_LOSS_FLOOR = 3.5       # accuracy の分母希釈を超える損（wt_loss を押し上げる帯）
ENIGMA_REPORT_ACC_LOSS_BONUS = 0.4       # need_acc_drop 時に ACC_LOSS_FLOOR 以上の罠へ足す重み
# 半強制帯（最善手の 9段 humanPolicy が [0.70, forced_hp_guard)）の条件。第3世代 Task A（spec §4.3）で緩めた
# （旧 0.10 / 0.06 / 0.35 / 0.8。最善手が 85〜93% を占める局面では残りの手の hp の合計が 7〜15% しか無く、旧条件はほぼ不成立）。
# 最善手が罠でない手番（E < ENIGMA9_NATURAL_TRAP_E）は最小 E を課さない（`enigma_report_fallback_pick` / `enigma_deficit_pick`）
ENIGMA_REPORT_SEMI_FORCED_MIN_HP = 0.03  # 同帯の通常 humanPolicy 下限
ENIGMA_REPORT_SEMI_FORCED_LOCAL_HP = 0.02  # 同帯で局所近傍（prox >= 0.5）の場合の下限
ENIGMA_REPORT_SEMI_FORCED_MAX_FIND = 0.45  # 同帯で許す find_hp 上限
ENIGMA_REPORT_SEMI_FORCED_MIN_E = 0.4    # 同帯の最小 E（最善手が罠の手番だけ）
ENIGMA_REPORT_RESCUE_MAX_FIND = 0.35     # 非人間的な最善手の救済で最善手が罠のときの find_hp 上限（第3世代で半強制帯の値から切り離した旧値）
ENIGMA_REPORT_SEMI_FORCED_E_RATIO = 0.75 # 同帯の E >= これ × best_E（差し替えの出口は頭打ちなし・序盤の劣勢は min(best_E, 4.0)）
ENIGMA_REPORT_SEMI_FORCED_CLOSE_LOSS = 3.0  # 同帯で接戦側に許す損
ENIGMA_REPORT_MID_SWAP_LOSS = 2.5        # 0.5 <= best_E < 2.0 橋渡し・不自然最善救済の上限（目）
ENIGMA_REPORT_TERMINAL_MIN_HP = 0.05     # 終局帯 swap の humanPolicy 下限
ENIGMA_REPORT_TERMINAL_MIN_VISITS = 10   # 終局帯 swap に要る visits（子プローブ無しの生 loss 蜃気楼を防ぐ・VEIL_TERMINAL_MIN_VISITS と同値）
# 挑戦者の net（レポート引き下げ ON のときだけ・2026-12-21 第2世代 Task 2・`enigma9_deceptive_natural_score`）:
# 「9段が打たない手ほど加点」（own_rare・最大 +1.0）をやめ、「9段が自然に打つ手ほど加点・ただし受けやすい手には付けない」
# 擬装自然度（最大 +0.45）に替える。reply_rare は E が小さい手（0.4 目の小技）で E に比例して減らす
ENIGMA_REPORT_W_DECEPTIVE_NAT = 0.45     # 擬装自然度の重み（目相当・挑戦者だけ・ヨセは 0）
ENIGMA_REPORT_NAT_HP_REF = 0.20          # 擬装自然度が満額になる自手の 9段 humanPolicy（これ以下は比例）
ENIGMA_REPORT_UNDERDOG_MIN_HP = 0.01     # 束 ON の劣勢演出の罠: 追加プローブと選択に課す自手の 9段 humanPolicy の下限
#   （2026-12-21・Gemini 案。13路 15 手中 7 手が hp 0.1〜0.4% だった。順位にも擬装自然度 W_DECEPTIVE_NAT × min(1, hp / NAT_HP_REF) を足す）
ENIGMA_REPORT_REPLY_RARE_E_REF = 1.0     # reply_rare を満額にする E（目）。これ未満は E / これ 倍（下限 0.25 倍）
ENIGMA_REPORT_REPLY_RARE_MIN_SCALE = 0.25  # reply_rare の減衰の下限（倍）
ENIGMA_REPORT_FIND_GATE_START = 0.50     # 擬装自然度を減らし始める find_hp（ここから ENIGMA9_OWN_RARE_FIND_FADE で 0）
ENIGMA_REPORT_RING_EASY_FIND = 0.50      # 罠の輪: これ以上の find_hp（受けやすい手）は E が増えても罠と表示しない
# 「罠を壊さない」条件の盤ごとの組（`enigma_report_fallback_pick` / `enigma_report_keep_trap` に渡す・クラス属性 TRAP_KEEP）。
# 既定（関数の trap_keep=None）は第2世代 Task 1 のまま＝差し替え先の E >= 0.70 × 最善手（頭打ちなし）。13路は 2026-12-21 に緩めた:
# 13路では最善手の E が 3.5〜8 と大きい手番が多く、0.7 倍の条件がそれ自体十分受けにくい手（find_hp <= 0.1）まで落として
# 一致率を戻していた（劣勢演出 50 手で束の下げ幅 −4.1pt → −0.8pt）。要求 E に天井を入れ（0.5 × min(best_E, 2.5) <= 1.25）、
# 受けやすい手（find_hp > 0.5。最善手自身がそれより受けやすければ最善手の find_hp 超）へは替えない条件を全分岐に掛け、
# 勝勢の差し替えでは E >= 0.30 かつ find_hp <= 0.25 の手を「罠を壊していない受けにくい手」として残す。
#   ratio / e_cap: 罠の手番の要求 E = ratio × min(best_E, e_cap)（出口の全分岐・橋渡し・救済・勝勢の差し替え）
#   min_e: 余剰リードの罠と（最善手の E >= 2 の）救済の E 下限 / semi_ratio: 半強制帯の要求 E = max(0.8, semi_ratio × min(best_E, e_cap))
#   easy_find_follows_best: 最善手が罠の手番も find_hp <= max(0.5, 最善手の find_hp) を要求する（False は罠でない手番だけ 0.5）
#   keep_find / keep_find_max: 勝勢の差し替えの find_hp 上限 = min(keep_find_max, max(keep_find, 最善手 + 0.05))
#   abs_e / abs_find: 勝勢の差し替えの絶対救済（None = なし）
# 19路（`ENIGMA_REPORT_TRAP_KEEP_19`）も 2026-12-21 に 13路より一段厳しい天井を入れた（Gemini 案）: 大差・勝勢で最善手の
# E が 2.3〜7.6 の手番に、0.7 倍の条件が十分受けにくい自然な罠（find_hp <= 0.1）まで落としていた。要求 E = 0.6 × min(best_E, 3.0)
# （<= 1.8）・半強制帯 max(0.8, 0.65 × min(best_E, 3.0))・下限 1.0、受けやすい手の禁止は最善手が罠の手番にも掛け、
# 勝勢の差し替えでは E >= 0.80 かつ find_hp <= 0.20 の手を残す。
ENIGMA_REPORT_TRAP_KEEP = {
    "ratio": ENIGMA_REPORT_SURPLUS_E_RATIO, "e_cap": math.inf, "min_e": ENIGMA_REPORT_SURPLUS_MIN_E,
    "semi_ratio": ENIGMA_REPORT_SEMI_FORCED_E_RATIO, "easy_find_follows_best": False,
    "keep_find": ENIGMA_REPORT_KEEP_FIND, "keep_find_max": math.inf, "abs_e": None, "abs_find": None,
}
ENIGMA_REPORT_TRAP_KEEP_13 = {
    "ratio": 0.50, "e_cap": 2.5, "min_e": 1.0,
    "semi_ratio": 0.50, "easy_find_follows_best": True,
    "keep_find": 0.45, "keep_find_max": 0.50, "abs_e": 0.30, "abs_find": 0.25,
}
ENIGMA_REPORT_TRAP_KEEP_19 = {
    "ratio": 0.60, "e_cap": 3.0, "min_e": 1.0,
    "semi_ratio": 0.65, "easy_find_follows_best": True,
    "keep_find": 0.40, "keep_find_max": 0.50, "abs_e": 0.80, "abs_find": 0.20,
}
# 9路（2026-12-22）: 13路と同じ形で、E の縮尺だけ小さくする（9路の E は 1 手の損の大きさが小さい）
ENIGMA_REPORT_TRAP_KEEP_9 = {
    "ratio": 0.50, "e_cap": 2.0, "min_e": 0.8,
    "semi_ratio": 0.50, "easy_find_follows_best": True,
    "keep_find": 0.45, "keep_find_max": 0.50, "abs_e": 0.30, "abs_find": 0.25,
    # 余剰リードから払わない差し替え（橋渡し・救済・小損）は、損が相手の期待損失 E をこれより超えたら打たない（9路だけ）。
    # 実測 2026-12-22（2500 相当の相手・308 手）: 損が E を 0.5 目以上超える外しの差し引きは 1 手 −2.9 目
    "pay_margin": 0.3,
}
# 9路だけ: 負けている手番（リード < 0）で外す手に払ってよい損の上限（目・レポート引き下げ ON のとき）。同じ実測で、
# 3〜4 目の劣勢のまま 1.5〜3 目の損を続けて負けた局が 5 敗のうち 4 局
ENIGMA_REPORT_BEHIND_MAX_LOSS_9 = 1.0
# 9路だけ: この手数未満はレポート引き下げ ON でも従来の net（9段が打たない手ほど加点する own_rare つき）を使う＝序盤の研究外し。
# 13/19路の擬装自然度をそのまま使うと、黒の初手 3-5（9段 0.3%・損 0.1 目）が 5-5（最善手・9段の定番）に戻る
ENIGMA_REPORT_OWN_RARE_UNTIL_9 = 6
# 9路の選んだ手の読み直し（レポート引き下げ ON のときだけ・spec 2026-12-22-enigma9-v3-design.md）: 子局面 500v の検証は
# 1 局に約 0.55 手、損を 2 目以上小さく見積もる（1 局に約 2 目を余計に失う）。選んだ手だけ 1000v で読み直し、リードが 0.7 目以上
# 下がったら読み直した値で選び直す。実測（見落とし 44 手・普通の手 70 手）: 見落としの 55%（目数で 56%）を捕まえ、普通の手を疑うのは 1%。
# 2000v にしても 57%（66%）と 7% で割に合わない
ENIGMA_REPORT_CONFIRM_VISITS_9 = 1000
ENIGMA_REPORT_CONFIRM_DROP_9 = 0.7
ENIGMA_REPORT_CONFIRM_ROUNDS_9 = 3  # 1 手番で読み直す最大回数
# 9路だけ: ほかの出口に替え先が無く最善手になる手番の、最後の差し替え（`enigma_report_last_resort_pick`・レポート引き下げ ON のとき）。
# 費用 = 損 −（E − 最善手の E）＝最善手を打ったときに比べて失う見込みの目数。打った後もリードが残る手だけに使う: 実測（2500 相当の
# 相手・60 局の 82 手）で、相手の直後の損との差し引きは、応じられるとリードがマイナスになる 55 手が 1 手 −0.4 目、残る 27 手はほぼ 0 目
ENIGMA_REPORT_LAST_RESORT_9 = {
    "max_loss": 3.0, "max_cost": 1.5,      # 1 手の損と費用の上限（目）
    "min_lead": 0.0,                       # 打った後のリードの下限（正しく応じられた場合・目）
    "min_hp": 0.01, "max_find": 0.50,      # 9段が打つ確率の下限・相手が正しい受けを見つける確率の上限
    "semi_min_hp": 0.02, "semi_max_find": 0.35,  # 最善手が 9段のほぼ打つ手（70% 以上・forced_hp_guard 未満）のとき
    "probes": 4,                           # 通常の上限 cap の外から追加で読む候補の数
}

# 9路のレポート引き下げ ON のヨセ判定: 所有率の絶対値がこれ未満の点を「まだ決まっていない点」と数え、毎手番判定し直す
# （従来は 0.5 未満で数え、一度ヨセになったら戻らない）。実測 2026-12-22（2500 相当の相手・220 局の 34 手目以降 1972 手番）:
# 「続く相手の 3 手に 2 目以上の間違いが出るか」を当てる力（AUC）は 手数 0.62・0.5 未満の点 0.64〜0.68・0.9 未満の点 0.73。
# 従来の判定は 34 手目以降の 87% をヨセにしていた。0.9 未満が 8 点以下なら間違いは 11%、9 点以上なら 29%。
# 34 手より前は 8 点以下でも 17% 以上あるので、手数の下限（endgame_move）は残す
ENIGMA_REPORT_UNSETTLED_ABS_9 = 0.9

# 「二段の漏斗」: 9路の通常解析（1000visits・wRN=0.04）は visits を1〜3手に集中させる
# ため、visits >= 10 の候補だけでは外し候補が 0〜1 手しか残らない（実測 2026-08-10・
# 校正局 move 8: moveInfos 74手のうち visits>=10 は 2手・visits>=2 でも 3手）。そこで
# プールは visits >= 1（＝KataGo が一瞥した全手）まで広げ、最終的な損失と勝率は
# **子局面プローブ（全候補 500visits の独立解析）の検証値**で確定させる。浅い候補の
# 生 loss は打つ側に楽観的（過小評価）なので、「生 loss > cap なら真の loss も > cap」
# ＝事前足切りの向きは安全、逆に「生 loss <= cap だが真は超える」1visit の蜃気楼は
# プローブ後の検証 cap が落とす。スコアの真偽を分離できるのは同深さ検証だけ、という
# ai:tsumego の教訓と同じ形（あちらは gain、こちらは loss/勝率）。


def enigma9_ponder_order(human_policy, board_size):
    """先読みで温める相手の応手の順序＝humanSL humanPolicy（相手の応手分布）の降順（盤上全点）。

    KataGo の visits 順ではなく humanSL 順にするのは実測による（2026-08-27・13路 監視対局 3局
    148局面・オフライン検証 `ponder_pick_probe.py`）: 実際の応手が上位 K に入る率は
    KataGo visits 順(500v) top-1/3/5 = 18.9/38.5/47.3%、humanSL 9d 全盤順 top-1/3/5 = 35.1/53.4/62.2%、
    旧 K1+H2 = 50.0%。KataGo 本命は humanSL 順の6番手（+6pt）より寄与が小さいので外した。
    非合法点（-1）・hp 0 の点・pass は候補にしない。合法性の最終判定は発行側（sim.play）。
    """
    bx, by = board_size
    hp_of = enigma9_hp_lookup(human_policy, board_size)
    scored = []
    for x in range(bx):
        for y in range(by):
            gtp = Move((x, y)).gtp()
            scored.append((hp_of(gtp), gtp))
    return [gtp for hp, gtp in sorted(scored, key=lambda t: -t[0]) if hp > 0]


def enigma9_ponder_jobs(picks, wave2=ENIGMA9_PONDER_WAVE2):
    """先読みジョブを価値順に並べる: root#1, root#2, wave2#1, root#3, wave2#2, root#4, ...

    root（応手局面の通常解析・2000v）は的中時に 1.1〜1.4 秒、wave2（その局面の子プローブ
    8本×(500v+8v)）は 1.0〜1.4 秒を削るが、wave2 は root の約2倍の visits を食うので
    「次の root を先に、wave2 は上位 `wave2` 本だけ」の並びにする。own（自ノードのフル解析）は
    呼び出し側が末尾に足す。
    """
    picks = list(picks)
    jobs, w = [], 0
    for i, gtp in enumerate(picks):
        jobs.append(("root", gtp))
        if i >= 1 and w < wave2 and w < len(picks):
            jobs.append(("wave2", picks[w]))
            w += 1
    while w < min(wave2, len(picks)):
        jobs.append(("wave2", picks[w]))
        w += 1
    return jobs


class PonderLanes:
    """価値順のジョブ列を同時 `lanes` 本まで流す小さなスケジューラ。

    KataGo の analysis engine は priority で**並べ替える**だけで同時実行本数は絞れない
    （numAnalysisThreads=12 まで全部走り GPU を分け合う）ので、「最も有力な応手から順に
    温まり切る」にはこちらで本数を絞る必要がある（実測 2026-08-27: 全部同時発行だと 2000v×9 が
    横並びで進み、アプリの約 2.8 秒では 1 本も温まり切らなかった）。
    `start(job, done)` は発行だけして返り、完了時に `done()` を呼ぶ（同期的に呼んでもよい）。
    `cancelled()` が真になったら以降は発行しない。
    """

    def __init__(self, jobs, lanes, start, cancelled):
        self._jobs = list(jobs)
        self._lanes = max(1, int(lanes))
        self._start = start
        self._cancelled = cancelled
        self._running = 0
        self._lock = threading.Lock()

    def run(self):
        self._fill()

    def _fill(self):
        while True:
            with self._lock:
                if self._running >= self._lanes or not self._jobs:
                    return
                if self._cancelled():
                    self._jobs = []
                    return
                job = self._jobs.pop(0)
                self._running += 1
            self._start(job, self._done)  # ロックの外＝start が同期的に done を呼んでもよい

    def _done(self):
        with self._lock:
            self._running -= 1
        self._fill()


def enigma9_hp_lookup(human_policy, board_size):
    """humanPolicy のフラット配列を gtp -> 値の関数に変換する（盤サイズ指定版）。

    KataGo の humanPolicy は非合法点に -1 を入れるので 0 にクランプして返す。
    """
    bx, by = board_size

    def lookup(gtp):
        if gtp == "pass":
            return max(0.0, human_policy[-1]) if len(human_policy) > bx * by else 0.0
        try:
            move = Move.from_gtp(gtp)
        except Exception:
            return 0.0
        if move.coords is None:
            return 0.0
        x, y = move.coords
        idx = (by - 1 - y) * bx + x
        return max(0.0, human_policy[idx]) if 0 <= idx < len(human_policy) else 0.0

    return lookup


def enigma9_admissible(candidates, best_gtp, cap, min_winrate):
    """予算内で安全に外せる非最善候補を返す（humanPolicy 不要の足切り）。

    candidates は `parity9_build_candidates` が作る {"gtp","loss","visits","wr"}。
    loss は relativePointsLost（打つ側視点に符号済み）、wr は打つ側視点の
    着手後勝率（探索値＝相手の最善応手込み）なので、cap と min_winrate の
    2条件がそのまま「明らかな悪手を打たない」「間違えなければ勝てる形を保つ」
    の安全ゲートになる。pass は外し候補にしない（対局終了に直結するため）。
    """
    return [
        c for c in candidates
        if c["gtp"] != best_gtp and c["gtp"] != "pass"
        and c["loss"] <= cap
        and (c.get("wr") is None or c["wr"] >= min_winrate)
    ]


def enigma9_shortlist(pool, k, trusted_visits=ENIGMA9_TRUSTED_VISITS):
    """子局面をプローブする挑戦者を k 手まで返す（二段の漏斗）。

    第1段: visits >= trusted_visits の候補（生 loss が信用できる）を損失の
    安い順（同着は visits 多い順）。第2段: それ未満の浅い候補を visits の
    多い順（同着は生 loss の安い順）で残り枠に詰める。浅い候補の生 loss は
    楽観バイアスがあり順位づけに使えないため、探索が深い（＝KataGo が
    多少は見込んだ）順を優先する。最終採否は子局面プローブの検証値が決める。
    """
    tier1 = sorted(
        [c for c in pool if c.get("visits", 0) >= trusted_visits],
        key=lambda c: (c["loss"], -c.get("visits", 0)),
    )
    tier2 = sorted(
        [c for c in pool if c.get("visits", 0) < trusted_visits],
        key=lambda c: (-c.get("visits", 0), c["loss"]),
    )
    return (tier1 + tier2)[:k]


def _enigma9_spread_picks(items, k):
    """loss 昇順の items から k 手を等間隔（両端を含む）に選ぶ。n<=k なら全部、k==1 なら最も高い手。"""
    n = len(items)
    if k <= 0 or n == 0:
        return []
    if n <= k:
        return list(items)
    if k == 1:
        return [items[-1]]
    idx = sorted({round(i * (n - 1) / (k - 1)) for i in range(k)})
    return [items[i] for i in idx]


def enigma9_shortlist_spread(pool, base_k, extra, trusted_visits=ENIGMA9_TRUSTED_VISITS):
    """罠探索の拡張: 従来の shortlist（安い順 base_k 手）＋残りの候補から loss の範囲で等間隔に extra 手。

    返り値は base + extras（base は `enigma9_shortlist` と同一・extras は重複なし）。extra <= 0 なら
    `enigma9_shortlist(pool, base_k)` と同一＝ビット同一。extras は残りの trusted（visits >=
    trusted_visits）を loss 昇順に並べて `_enigma9_spread_picks` で等間隔に取り（最安と最高を含む＝
    cap の帯を端まで見る）、足りなければ浅い候補を visits 多い順で埋める。

    根拠（実測 2026-09-02・13路7局）: 従来は安い順の7手しかプローブしないので、候補が8手を超える
    118手番でプローブした挑戦者の最大 loss は cap の 0.38 倍（中央値）＝cap 5目の手番で 2目より
    高い手を一度も調べていなかった。一方 probe 済み1502候補では E と vloss が正の相関（0.24）で
    E>=2 の罠は loss<0.3 の候補の 6%、4目超の候補の 21%＝大きい罠は高い帯に多い。代金の上限（cap・
    勝率フロア・cost_weight）は変えず、探す範囲だけ広げる。最終採否は従来どおり子局面プローブの
    検証値と net 比較が決める。
    """
    base = enigma9_shortlist(pool, base_k, trusted_visits)
    if extra is None or extra <= 0:
        return base
    taken = {c["gtp"] for c in base}
    rest = [c for c in pool if c["gtp"] not in taken]
    trusted = sorted(
        [c for c in rest if c.get("visits", 0) >= trusted_visits],
        key=lambda c: (c["loss"], -c.get("visits", 0)),
    )
    shallow = sorted(
        [c for c in rest if c.get("visits", 0) < trusted_visits],
        key=lambda c: (-c.get("visits", 0), c["loss"]),
    )
    picks = _enigma9_spread_picks(trusted, int(extra))
    if len(picks) < extra:
        picks += shallow[: int(extra) - len(picks)]
    return base + picks


def enigma9_wave2_targets(move_infos, player, base_k, extra, cap, trusted_visits=ENIGMA9_TRUSTED_VISITS):
    """先読み wave2 の温め対象（gtp のリスト）: 従来の visits 上位 base_k（pass 除く）＋ spread の追加分。

    move_infos は予測した応手局面の KataGo 生 moveInfos（scoreLead は黒視点）。extra <= 0 または cap が
    None なら従来どおり上位 base_k だけ＝ビット同一。追加分は「その局面で generate_move が組む
    shortlist」を近似する: 最善手（order 0）基準の打つ側視点の損失を cap 以下に絞った挑戦者プールへ
    `enigma9_shortlist_spread(pool, base_k-1, extra)` を当て、上位 base_k に無い手を順に足す
    （勝率フロアは見ない＝温めは上位集合でよい。外れても GPU の遊び時間を使うだけ）。
    """
    infos = sorted(move_infos or [], key=lambda d: d.get("order", 10**6))
    top = [d["move"] for d in infos[:base_k] if d.get("move") and d["move"] != "pass"]
    if extra is None or extra <= 0 or cap is None or not infos:
        return top
    ref = infos[0].get("scoreLead")
    if ref is None:
        return top
    sign = 1 if player == "B" else -1
    ref_p = sign * ref
    pool = []
    for d in infos[1:]:
        g, sl = d.get("move"), d.get("scoreLead")
        if not g or g == "pass" or sl is None:
            continue
        loss = max(0.0, ref_p - sign * sl)
        if loss <= cap + 1e-9:
            pool.append({"gtp": g, "loss": loss, "visits": d.get("visits", 0)})
    out = list(top)
    for c in enigma9_shortlist_spread(pool, base_k - 1, extra, trusted_visits):
        if c["gtp"] not in out:
            out.append(c["gtp"])
    return out


def enigma9_verified_metrics(child_analysis, player):
    """子局面 root から (lead_after, wr_after)（どちらも打つ側視点）を返す。

    child_analysis は候補手を1手進めた局面の KataGo 生レスポンス。root の
    scoreLead / winrate は常に黒視点なので打つ側視点へ変換する。子局面 root は
    相手の応手を実際に探索した後の値＝「この手を打って最善で返されたときの
    形勢」で、親解析で浅くしか読まれなかった候補の生 loss（楽観的）より信用
    できる。候補同士は同 visits の独立解析なので、最善手の子局面との差を
    検証済み損失として使える（系統誤差が差分で相殺される）。
    """
    root = (child_analysis or {}).get("rootInfo", {})
    lead = root.get("scoreLead")
    wr = root.get("winrate")
    lead_after = None if lead is None else (lead if player == "B" else -lead)
    wr_after = None if wr is None else (wr if player == "B" else 1.0 - wr)
    return lead_after, wr_after


def enigma9_reply_table(move_infos, opponent,
                        ref_min_visits=ENIGMA9_REPLY_REF_MIN_VISITS,
                        include_min_visits=ENIGMA9_REPLY_MIN_VISITS):
    """子局面（候補手を打った後）の解析から相手の応手損失テーブルを作る。

    move_infos は KataGo 生レスポンスの moveInfos（scoreLead は常に黒視点）。
    返り値は (replies, best_reply_gtp)。replies は [{"gtp","loss","visits"}] で、
    loss は**応手側（相手）視点**の目損（最善応手基準・0 クランプ）。

    基準（最善応手のスコア）は visits >= ref_min_visits の応手から取る:
    浅い visits の scoreLead は応手側に楽観的に出るため、基準に混ぜると
    全応手の損失が一律にかさ上げされて E が膨らむ（1visit の蜃気楼が
    基準を乗っ取る、`PARITY9_MIN_VISITS` と同じ理由の基準側）。E に算入する
    側は include_min_visits まで緩める: 浅い応手の損失は過小評価側に
    倒れるので E は保守的になるだけで安全。
    """
    opp_sign = 1 if opponent == "B" else -1
    entries = [
        {"gtp": d["move"], "score": opp_sign * d.get("scoreLead", 0.0), "visits": d.get("visits", 0)}
        for d in move_infos
    ]
    reliable = [e for e in entries if e["visits"] >= ref_min_visits]
    ref_pool = reliable if reliable else entries
    if not ref_pool:
        return [], None
    best_entry = max(ref_pool, key=lambda e: (e["score"], e["visits"]))
    ref = best_entry["score"]
    replies = [
        {"gtp": e["gtp"], "loss": max(0.0, ref - e["score"]), "visits": e["visits"]}
        for e in entries
        if e["visits"] >= include_min_visits
    ]
    return replies, best_entry["gtp"]


def enigma9_expected_punish(replies, hp_of, punish_cap=ENIGMA9_PUNISH_CAP):
    """humanSL 応手分布で重みづけた相手の期待損失（目）とカバレッジを返す。

    E = Σ hp(r)·min(loss_r, cap) / Σ hp(r)。カバレッジ（Σ hp(r)、正規化前）が
    小さいときは「人間が打ちそうな応手が KataGo に探索されていない」＝E の
    信頼度が低いが、その質量は多くの場合『自然に見えるが読む価値がない手』＝
    むしろ罠が効いている状況なので、E を膨らませる方向には使わず
    renormalize に留める（見つけにくさは reply_rare 項が別途拾う）。
    """
    total = sum(hp_of(r["gtp"]) for r in replies)
    if total <= 0.0:
        return 0.0, 0.0
    e = sum(hp_of(r["gtp"]) * min(r["loss"], punish_cap) for r in replies) / total
    return e, total


def enigma9_reply_findability(replies, hp_of, adequate_loss=ENIGMA9_ADEQUATE_LOSS):
    """「十分な応手（損失 adequate_loss 以下）」のうち最も見つけやすい手の hp を返す。

    ユーザー要件 (b) は「相手の**最善手**の humanPolicy が低い手」だが、最善手の
    hp だけを見ると『hp の高い十分な別解』がある局面（＝実は簡単）を難解と
    誤認する。十分な応手の hp 最大値なら「人間がどれかは見つけられるか」を
    直接測れる。基準応手自身が loss 0 で必ず含まれるので、応手が1つでも
    あれば空にならない。
    """
    return max((hp_of(r["gtp"]) for r in replies if r["loss"] <= adequate_loss), default=0.0)


def enigma9_rarity(hp, book=ENIGMA9_HP_BOOK):
    """humanPolicy を「意外さ」0〜1 に変換する（book 以上は 0＝定跡・本の手）。"""
    if hp is None:
        return 0.0
    return max(0.0, 1.0 - max(0.0, hp) / book)


def enigma9_own_rare_find_gate(reply_findability, fade_start=ENIGMA9_OWN_RARE_FIND_FADE):
    """own_rare の「応手が自明な手」減衰係数 0〜1（find_hp <= fade_start は 1.0＝ビット同一）。

    own_rare は「相手の研究した定跡・手筋を外す」ための加点だが、正解応手が
    ほぼ確実に見つかる手（find_hp が 1 に近い）では手の珍しさが難解さを一切
    生まない。実測 2026-09-01（game_20260901_180139 move 36・13路・aim_jigo
    消費モード）: B10 は E=0.03・find_hp=0.983（9段の正解 A10 が 98.3%）なのに
    own_rare 0.99 だけで net が最善 B5（net 0.18）を上回り、0.94 目払って
    「誰でも正答できる手」に外した＝ヨセ（追記6・w_own=0）と同じ own_rare
    支配の中盤版。reply_rare は find_hp >= ENIGMA9_HP_BOOK(0.25) で 0 に
    張り付き「それ以上自明」を罰しないので、この係数が唯一の狙い撃ちになる。
    ハード閾値でなく線形ランプなのは find_hp が humanSL の run 間分散
    （±0.05〜0.09・TensorRT バッチ非決定性）で揺れるため（崖だと境界の候補の
    採否が run ごとに反転する）。fade_start 以下の候補と既存の校正例（9路
    序盤 F7 find 0.17 / 勝勢 F3 find 0.059 / ヨセ校正 find 0.828〜0.891）は
    すべてビット同一。E・reply_rare は触らない＝find が高くても期待お仕置きで
    net が勝つ本物の罠（実測 move 38 C11: E=0.84・find=0.715）はそのまま採る。
    """
    if reply_findability is None or reply_findability <= fade_start:
        return 1.0
    if fade_start >= 1.0:
        return 1.0
    return max(0.0, (1.0 - reply_findability) / (1.0 - fade_start))


def enigma9_locality(coords, anchors, stddev):
    """候補手のアンカー近傍度 0〜1 ＝ max_a exp(-|m-a|^2 / (2σ^2))。

    アンカーは「相手の直前手」と「KataGo 最善手」の2点 max（Hunt の Focus と同形。平均は
    盤の反対側の2点で幻影中心になるので取らない）。coords が None（pass）・アンカー無し・
    σ<=0 は 1.0＝局所性なし（OFF と同値）。
    """
    if coords is None or not anchors or stddev is None or stddev <= 0:
        return 1.0
    x, y = coords
    var = float(stddev) ** 2
    best = 0.0
    for ax, ay in anchors:
        d2 = (x - ax) ** 2 + (y - ay) ** 2
        best = max(best, math.exp(-0.5 * d2 / var))
    return best


def enigma9_anchors(last_move_coords, best_gtp):
    """局所性のアンカー座標列。相手の直前手（None/pass は省く）＋ KataGo 最善手（pass は省く）。"""
    anchors = []
    if last_move_coords is not None:
        anchors.append(tuple(last_move_coords))
    if best_gtp and best_gtp != "pass":
        try:
            coords = Move.from_gtp(best_gtp).coords
        except Exception:
            coords = None
        if coords is not None:
            anchors.append(tuple(coords))
    return anchors


def enigma9_spending_plan(lead, target, max_loss, large_cap):
    """勝勢時の外し予算を (cap, cost_weight, budget) で返す（ヨセ前専用）。

    budget = lead − target が max_loss を超えている（＝通常 cap いっぱい外しても
    目標差 2.0 目より内側に縮まらない勝勢）とき、cap を min(large_cap, budget)
    まで緩和し、net スコアの損失項の重みを cost_weight = max_loss / budget に
    割り引く。**cap を広げるだけでは帯は使われない** — 選択則
    `net = 難解さ − 損失` は損失を等価で引くので、E が典型 0.2〜2 目のなかで
    3〜5 目の勝負手は net で必ず負ける（実測 2026-08-10 実戦ログ
    game_20260810_193156: リード +8〜+38 の中盤後半が cap 1.2 で admissible=0 の
    連続＝強制最善手になり、一致率が異常に高くなった）。余剰リードは「安く使える」
    のが勝勢の意味なので、損失の実効単価を予算に反比例させる。budget が max_loss
    へ縮むと cost_weight は連続的に 1.0 へ戻る（モード境界の不連続なし）。

    lead が None（root 解析なし）や budget <= max_loss では従来どおり
    (max_loss, 1.0, budget)。cap は max_loss を下回らない（large_cap の誤設定guard）。
    勝敗の安全は従来どおり検証済み損失 <= cap と着手後勝率フロアが担保し、
    毎手 budget を使うと lead は target + max_loss 近傍へ単調収束する＝
    「2目差で勝つ」に向かって余剰を難解さへ変換する設計。
    """
    if lead is None:
        return max_loss, 1.0, None
    budget = lead - target
    if budget <= max_loss or max_loss <= 0.0:
        return max_loss, 1.0, budget
    cap = max(max_loss, min(large_cap, budget))
    return cap, max_loss / budget, budget


def enigma9_aim_cap(lead, target, cap):
    """aim_jigo モードの中盤 cap 締め（ヨセ予算 `min(max_loss, lead - target)` の中盤版）。

    通常モードの中盤 cap は lead と無関係（max_loss、勝勢時は spending_plan が緩和）
    だが、aim_jigo は「target（既定 -1.0）を着手後も割らない」が唯一の安全条件なので、
    cap を余剰 budget = lead - target で頭打ちにする。lead <= target なら 0＝
    呼び出し側が最善手に倒れて維持/挽回する（優先度 持碁 > 2目以内の負け > それ超、
    の「それ超を避ける」と「持碁へ寄せる」を同じ1本で実装）。lead が None
    （root 解析なし）は None を返し、呼び出し側がフェイルセーフ（最善手）に倒す。
    """
    if lead is None:
        return None
    return min(cap, max(0.0, lead - target))


def enigma9_own_rarity_weight(in_yose, base=ENIGMA9_W_OWN_RARE):
    """net の「自手の意外さ」項の重み。ヨセでは 0（＝この項を使わない）。

    own_rare は「相手の研究した定跡・手筋を外す」ための項なので、外す対象の
    知識が残っている序盤〜中盤の道具（要件1）。ヨセに入ると E も応手の
    見つけにくさも候補間で横並びに潰れる（実測 2026-08-22・校正局
    parity9-vs-human-20260808-parity9b move 53・白 lead+5.6: 最善 E9 が
    E=0.19/find_hp=0.891、挑戦者 J8 が E=0.32/find_hp=0.828）ので、net の
    差は own_rare がそのまま決める＝**予算内で最も humanPolicy の低い手**が
    機械的に選ばれる（J8 は hp 0.1% で意外さ +0.996 を得て 0.27 目払って採用
    された。罠の価値は E 差 0.13 目しかない）。ヨセは1手の目数がほぼ確定して
    いて手順も一本道なので、これは相手から見て「人間が打たない手」にしかならず
    （jigo の `jigo_endgame_humanstyle` がヨセ委譲を入れたのと同じ理由）、
    ユーザー報告の症状そのもの。ヨセの外しは E（相手が実際に間違える期待損失）と
    応手の見つけにくさ＝**本物の罠**だけで正当化する。
    """
    return 0.0 if in_yose else base


def enigma9_yose_probe_skippable(lead, target, max_loss, margin=ENIGMA9_FAST_YOSE_MARGIN):
    """ヨセの外し予算 cap を、専用の判定クエリ（Probe）なしで確定できるか。

    ヨセの cap は `min(max_loss, lead - target)` なので、余剰 `lead - target` が
    max_loss を十分上回っている（＝飽和帯）なら cap は lead の値によらず max_loss で、
    **lead をどの精度で測っても結果が変わらない**。この判定が True の手番だけ Probe を
    省く＝採用判断はビット同一のまま、ヨセの追加クエリが1本（実測 1.1 秒）消える。

    lead は通常解析 root の scoreLead（クエリ0本）を想定する。Probe は wideRootNoise=0
    で撃つのに対しこちらは 0.04＝root に候補を広げるノイズが乗るぶん僅かに揺れるので、
    飽和の判定に margin（既定 `ENIGMA9_FAST_YOSE_MARGIN`）を積む。接戦（余剰が
    max_loss + margin 未満＝lead がそのまま予算になる帯）では False を返して従来どおり
    Probe を撃つ＝**目差が予算を決める局面の精度は落とさない**。

    実測 2026-08-23（9路・盤面監視モード・game_20260823_024656.log）: ヨセ14手番の
    lead は 5.77〜34.48 目で cap は14本とも 1.60＝飽和しており、全手番が True 側。
    """
    if lead is None:
        return False
    return (lead - target) >= max_loss + margin


def enigma9_opening_handoff(depth, opening_moves):
    """序盤の HumanStyle 9段委譲（`enigma*_opening_humanstyle_moves`）を適用する手番か。

    「N 手まで」＝対局の最初の N 手（depth 0〜N−1）を 9 段が打ち、depth N から難解に戻る。
    0 以下で OFF（9路の既定）。スライダー値は float で来ることがあるので int に丸める。
    jigo のヨセ委譲 `_jigo_endgame_handoff` の鏡像（あちらは手数以上・sticky、こちらは
    手数未満・非 sticky＝手数だけで決まる）。
    """
    n = int(opening_moves or 0)
    return n > 0 and depth < n


def enigma9_pass_loss(candidate_moves):
    """通常解析の候補に pass があればその損失（relativePointsLost・打つ側視点に符号済み）。

    無ければ None（＝KataGo が pass を読んでいない＝終局の証拠なし）。
    policy フォールバック分岐の dict には relativePointsLost が無いので pointsLost。
    """
    for d in candidate_moves:
        if d.get("move") == "pass":
            return d.get("relativePointsLost", d.get("pointsLost"))
    return None


def enigma9_human_top(human_policy, board_size):
    """humanPolicy から (盤上最上位の gtp, その値, pass の値) を返す。壊れていれば None。

    配列長は 盤点数 + 1（末尾 pass）でなければならない。非合法点（-1）は
    `enigma9_hp_lookup` が 0 にクランプするので最上位には来ない。
    """
    bx, by = board_size
    if not human_policy or len(human_policy) != bx * by + 1:
        return None
    hp_of = enigma9_hp_lookup(human_policy, board_size)
    top_gtp, top_hp = None, -1.0
    for y in range(by):
        for x in range(bx):
            gtp = Move((x, y)).gtp()
            v = hp_of(gtp)
            if v > top_hp:
                top_gtp, top_hp = gtp, v
    return top_gtp, top_hp, hp_of("pass")


def enigma9_terminal_pass(pass_loss, pass_hp, top_hp, margin=_AREA_PASS_MARGIN):
    """終局判定: pass の損失が margin 未満 かつ 9d の humanPolicy で pass が最上位なら True。

    判定は `_area_scoring_should_pass`（HumanStyle / Fighting / Siege / Hunt が共有）と
    同一の `_pass_preferred`。目数だけで決めないのは area scoring ではダメが残っていても
    pass の損失が 0.1 目程度にしか出ないため（実測 2026-08-06・13路ダメ13個: pass_loss 0.10
    なのに humanPolicy(pass)=0.0000。ダメを詰め切ると 0.37〜0.75）。逆に humanPolicy
    だけで決めないのは、9d が「もう打つ手が無い」と見ても KataGo の chinese ルールでは
    死石の取り込みが残っていて pass が大損になる局面があるため（実測 game_20260828_065952
    move 80: PV に相手の pass が並ぶのに自分の pass は 126 目損）。
    """
    return _pass_preferred(pass_hp, top_hp, pass_loss, margin)


# 相手のパス後に「盤が決着している」と見なす |ownership| の下限（全点がこれ以上ならパス）。
# 実測 2026-08-28（2000visits・wRN=0）: 死石が盤に残る終局図でも全点 0.97〜1.00、ダメ・
# セキ・未決着の群は 0〜0.7 に落ちる。PARITY9_UNSETTLED_ABS(0.5) より厳しいのは、この
# 判定が KataGo の pass 評価（未取り込みの死石を生きと数える）を上書きする側だから
ENIGMA9_SETTLED_ABS = 0.9


def enigma9_board_settled(ownership, settled_abs=ENIGMA9_SETTLED_ABS):
    """全点の |ownership| >= settled_abs なら True（ownership が無ければ False＝保守側）。"""
    return bool(ownership) and all(abs(o) >= settled_abs for o in ownership)


def enigma9_terminal_move(top_gtp, candidate_moves, margin=_AREA_PASS_MARGIN):
    """9d の最上位の盤上の手を「終局処理の手」として採れるなら、その KataGo 損失を返す。

    KataGo の候補に無い手・損失が margin 以上の手は None（採らない＝最善手へ倒す）。
    終局帯の 9d の手は ダメ詰め・死石の取り込み・ツギ で、KataGo が読んでいれば
    損失はほぼ 0。読んでいない手や margin 以上の損と出る手は 9d の癖より KataGo を信じる。
    """
    if top_gtp is None or top_gtp == "pass":
        return None
    for d in candidate_moves:
        if d.get("move") == top_gtp:
            loss = d.get("relativePointsLost", d.get("pointsLost"))
            return loss if (loss is not None and loss < margin) else None
    return None


def enigma9_net_score(loss, e_punish, reply_findability, own_hp,
                      w_reply=ENIGMA9_W_REPLY_RARE, w_own=ENIGMA9_W_OWN_RARE,
                      cost_weight=1.0, locality=1.0):
    """難解さの正味スコア（目相当）＝ E + 応手の見つけにくさ + 近さ×自手の意外さ − 損失×重み。

    cost_weight は勝勢時の損失割引（`enigma9_spending_plan`）。通常は 1.0。
    locality は own_rare の局所化係数（`enigma9_locality`）。OFF なら 1.0＝従来式。
    own_rare は応手が自明な手（find_hp > 0.85）でさらに減衰する
    （`enigma9_own_rare_find_gate`・2026-09-01）。
    """
    return (
        e_punish
        + w_reply * enigma9_rarity(reply_findability)
        + w_own * locality * enigma9_own_rare_find_gate(reply_findability) * enigma9_rarity(own_hp)
        - cost_weight * max(0.0, loss)
    )


def enigma_report_reply_rare_scale(e_punish, e_ref=ENIGMA_REPORT_REPLY_RARE_E_REF,
                                   min_scale=ENIGMA_REPORT_REPLY_RARE_MIN_SCALE):
    """reply_rare の E による減衰係数 min_scale〜1（E >= e_ref は 1.0）。

    応手が見つけにくくても、間違えた相手の損が小さい手（E 0.35 の小技）は罠の価値が小さい。
    実測（spec 2026-08-10 追記12 実測1・13路 154 手番の OLS）: 相手の実損失を E・reply_rare・own_rare で
    回帰すると reply_rare は t=−0.4＝E を与件にすると寄与ゼロ。E の小さい手ほど reply_rare が net の
    大半を占めて目数を払う（2026-12-21 第2世代 Task 2）。
    """
    if e_punish is None:
        return min_scale
    return min(1.0, max(min_scale, e_punish / e_ref))


def enigma_report_nat_gate(reply_findability, start=ENIGMA_REPORT_FIND_GATE_START,
                           fade=ENIGMA9_OWN_RARE_FIND_FADE):
    """擬装自然度の「受けやすい手」減衰 0〜1（find_hp <= start は 1.0・fade 以上は 0.0・間は線形）。"""
    if reply_findability is None or reply_findability <= start:
        return 1.0
    if fade <= start:
        return 0.0
    return max(0.0, (fade - reply_findability) / (fade - start))


def enigma9_deceptive_natural_score(loss, e_punish, reply_findability, own_hp, *,
                                    w_reply=ENIGMA9_W_REPLY_RARE, w_nat=ENIGMA_REPORT_W_DECEPTIVE_NAT,
                                    cost_weight=1.0, locality=1.0):
    """レポート引き下げ ON の net（目相当）＝ E + 減衰した reply_rare + 擬装自然度 − 損失×重み。

    `enigma9_net_score` の own_rare（9段の humanPolicy が低いほど最大 +1.0）を、9段が自然に打つ手ほど
    加点する擬装自然度 w_nat × locality × 受けやすさの減衰 × min(1, own_hp / 0.20) に替える。
    最善手とヨセの手は呼び出し側が w_nat=0 を渡す（最善手は E + reply_rare だけ）。
    reply_rare は E < 1.0 の手で E に比例して減らす（`enigma_report_reply_rare_scale`）。
    根拠（2026-12-21 第2世代 Task 2）: レポート引き下げ ON の同じ局面の比較で、通常の外しの約半数が
    own_hp < 5%（19路 143/298・13路 80/156）。own_rare の加点は E の同じ手なら hp の低い手を選ぶ。
    spec 2026-12-17-enigma-natural-floor-design.md §4.2（19路）では hp < 0.5% の外しが払った損に
    見合わず（gain −0.86 目）、25% 以上の外しが +1.23 目。13路は帯ごとに単調でない（同 §4.2）。
    """
    eff_reply = w_reply * enigma9_rarity(reply_findability) * enigma_report_reply_rare_scale(e_punish)
    nat = 0.0
    if w_nat:
        hp = 0.0 if own_hp is None else max(0.0, own_hp)
        nat = (
            w_nat * locality * enigma_report_nat_gate(reply_findability)
            * min(1.0, hp / ENIGMA_REPORT_NAT_HP_REF)
        )
    return e_punish + eff_reply + nat - cost_weight * max(0.0, loss)


def enigma_report_ring_trap(delta_e, chosen_e, chosen_find, min_delta_e=TRAP_MIN_DELTA_E):
    """レポート引き下げ ON の「罠」の輪の判定。

    従来（E が最善手より min_delta_e 以上大きい）に「受けやすい手（find_hp >= 0.50）は除く」を足し、
    E >= 2.0 かつ find_hp <= 0.25 の強い罠は E の上積みが無くても罠と表示する（ΔE 床の絶対罠免除と同じ値）。
    """
    if chosen_find is None:
        return delta_e is not None and delta_e >= min_delta_e
    if delta_e is not None and delta_e >= min_delta_e and chosen_find < ENIGMA_REPORT_RING_EASY_FIND:
        return True
    return (
        chosen_e is not None
        and chosen_e >= ENIGMA_REPORT_ABS_TRAP_E
        and chosen_find <= ENIGMA_REPORT_ABS_TRAP_MAX_FIND
    )


def enigma9_choose(scored, best_gtp, margin):
    """net 最大の挑戦者を選ぶ。最善手を margin 以上上回るときだけ外す。

    scored には最善手のエントリが含まれていること（プローブ失敗などで
    無ければ比較の基準が無いので None＝外さない、のフェイルセーフ）。
    margin=0 は「同点なら外す」＝要件の『積極的に打つ』側に倒す。
    返り値: 外す候補の dict、外さないなら None。
    """
    best_entry = next((c for c in scored if c["gtp"] == best_gtp), None)
    if best_entry is None:
        return None
    challengers = [c for c in scored if c["gtp"] != best_gtp]
    if not challengers:
        return None
    top = max(challengers, key=lambda c: (c["net"], -c["loss"]))
    if top["net"] >= best_entry["net"] + margin:
        return top
    return None


def enigma9_choose_local(scored, best_gtp, margin, slack, stddev):
    """同点帯タイブレーク付きの選択（局所性オプション）。返り値 (pick or None, band)。

    挑戦者の net 最大 top から slack 以内の帯を作り、帯の中で prox（`enigma9_locality`）最大
    ＝最もアンカーに近い手を pick する（同点は net 大 → loss 小）。**pick 自身の net が
    最善手 + margin 以上のときだけ外す**（帯の最大 net で代理しない＝打つ手そのものが
    最善手に勝っていること）。slack <= 0 または stddev <= 0 は従来の `enigma9_choose` を
    そのまま返す＝OFF は採用判断がビット同一（net が完全同値の挑戦者があっても prox で
    並べ替えない）。
    """
    if slack is None or slack <= 0 or stddev is None or stddev <= 0:
        return enigma9_choose(scored, best_gtp, margin), []
    best_entry = next((c for c in scored if c["gtp"] == best_gtp), None)
    if best_entry is None:
        return None, []
    challengers = [c for c in scored if c["gtp"] != best_gtp]
    if not challengers:
        return None, []
    top = max(challengers, key=lambda c: (c["net"], -c["loss"]))
    band = [c for c in challengers if c["net"] >= top["net"] - slack]
    pick = max(band, key=lambda c: (c.get("prox", 1.0), c["net"], -c["loss"]))
    if pick["net"] >= best_entry["net"] + margin:
        return pick, band
    return None, band


def enigma9_delta_e_filter(scored, best_gtp, min_delta_e, cheap_loss,
                           abs_trap_e=0.0, abs_trap_max_find=ENIGMA_REPORT_ABS_TRAP_MAX_FIND):
    """ΔE 床: 挑戦者を「E を最善手より min_delta_e 以上多く買う」か「vloss <= cheap_loss」に絞る。

    abs_trap_e > 0 のときは、best_E が高すぎて ΔE が飽和した局面でも「E >= abs_trap_e かつ
    find <= abs_trap_max_find」の絶対的に難しい罠を免除する（難解＋19路のレポート引き下げ用）。
    返り値 (kept, dropped)。順序は保存し、最善手のエントリは常に kept。min_delta_e <= 0 は
    OFF（scored をそのまま返す＝難解（13路）とビット同一）、最善手のエントリが無い場合も
    フェイルセーフで何も落とさない（後段の enigma9_choose が None＝最善手に倒れる）。

    根拠（実測 2026-09-02・13路7局・外し200手）: net = E + rarity − cost_weight·vloss の
    rarity 項（own_rare 最大 1.0）と消費モードの cost_weight（0.1〜0.6）の組合せで、
    最善手より E の低い手でも「珍しい」だけで 3〜7 目払って選ばれていた（例: game_20260902_003240
    AI（黒）35手目 J5 vloss 3.48・E 2.65 < 最善 F6 の E 3.10）。ΔE<0.2 の外し 20 手の realized gain は
    −0.52 目、ΔE>=0.2 の 90 手は +0.79 目。安い外し（序盤の vloss 0.04〜0.18）は「定跡を外す」
    要件そのものなので cheap_loss で免除する。境界は浮動小数の丸めを吸収して inclusive。
    """
    if min_delta_e is None or min_delta_e <= 0:
        return list(scored), []
    best = next((c for c in scored if c["gtp"] == best_gtp), None)
    if best is None:
        return list(scored), []
    eps = 1e-9
    kept, dropped = [], []
    for c in scored:
        abs_trap_ok = (
            abs_trap_e > 0
            and c["e"] >= abs_trap_e - eps
            and c["find"] <= abs_trap_max_find + eps
        )
        if (
            c["gtp"] == best_gtp
            or c["e"] - best["e"] >= min_delta_e - eps
            or c["loss"] <= cheap_loss + eps
            or abs_trap_ok
        ):
            kept.append(c)
        else:
            dropped.append(c)
    return kept, dropped


def enigma9_near_pick(scored, best_gtp, margin):
    """点差の許容（難解＋ `near_margin`）: 最善手が net 競争に勝った手番で替える挑戦者を返す（無ければ None）。

    挑戦者のうち (1) net >= 最善手の net − margin、(2) E >= 最善手の E（罠度が下がらない）、
    (3) find_hp <= 最善手の find_hp（正しい受けが見つけやすくならない）をすべて満たす手の net 最大
    （同点は損失の小さい手）。scored は ΔE 床を通った後のエントリ（最善手を含む）＝床で落ちた手は対象外。
    margin <= 0（OFF）・最善手のエントリが無い・該当なしは None＝最善手のまま（ビット同一）。
    根拠（実測 2026-12-17・13路9局/19路5局のログ）: 最善手を打った手番のうち、net の差 0.5 以内で
    (2)(3) を満たす挑戦者が居たのは 1 局 1.3〜1.4 手番。最善手が勝つ主因は自手の珍しさ（hp の高い手ほど
    加点 0）で、E と受けの見つけにくさでは負けていない手がある。境界は浮動小数の丸めを吸収して inclusive。
    """
    if margin is None or margin <= 0:
        return None
    best = next((c for c in scored if c["gtp"] == best_gtp), None)
    if best is None:
        return None
    eps = 1e-9
    ok = [
        c for c in scored
        if c["gtp"] != best_gtp
        and c["net"] >= best["net"] - margin - eps
        and c["e"] >= best["e"] - eps
        and c["find"] <= best["find"] + eps
    ]
    if not ok:
        return None
    return max(ok, key=lambda c: (c["net"], -c["loss"]))


def enigma9_natural_pick(scored, best_gtp, max_loss, min_hp, guard_trap=True, trap_e=ENIGMA9_NATURAL_TRAP_E):
    """自然な手への差し替え（難解＋ `*_natural_loss`）: 最善手の代わりに打つ手を返す（無ければ None）。

    資格は全部 AND: 検証済み損失 <= max_loss、own_hp >= min_hp（9段の humanPolicy）、guard_trap なら罠の質の条件
    ＝「最善手が罠でない（E < trap_e）」か「E が最善手以上かつ find_hp が最善手以下」。
    選ぶのは guard_trap なら E − max(0, 損失) の最大（同点は find_hp の低い手）、序盤（guard_trap=False・罠を狙わない帯）は
    own_hp 最大（同点は損失の小さい手）。cap・勝率フロア・自然さの床は呼び出し側で通過済み。
    scored は **ΔE 床を通す前**のエントリ（最善手を含む）を渡すこと: 安い自然な手の大半は床（損 0.3 目超・ΔE < 0.2）で
    落ちるので、床の後から選ぶと在庫（13路の実戦 24 局で 1 局 1.8〜2.7 手番）がほぼ消える。
    勝勢の差し替え（`_winning_natural`）は trap_e に math.inf を渡す＝最善手が罠でも替える（並べ方は E − 損 のまま）。
    max_loss <= 0（OFF）・最善手のエントリ無し・該当なしは None。spec 2026-12-17-enigma-best-reduction-design.md §7。
    """
    if max_loss is None or max_loss <= 0:
        return None
    best = next((c for c in scored if c["gtp"] == best_gtp), None)
    if best is None:
        return None
    eps = 1e-9
    ok = [
        c for c in scored
        if c["gtp"] not in (best_gtp, "pass")
        and c["loss"] <= max_loss + eps
        and (c.get("own_hp") or 0.0) >= min_hp - eps
        and (
            not guard_trap
            or best["e"] < trap_e
            or (c["e"] >= best["e"] - eps and c["find"] <= best["find"] + eps)
        )
    ]
    if not ok:
        return None
    if guard_trap:
        return max(ok, key=lambda c: (c["e"] - max(0.0, c["loss"]), -c["find"]))
    return max(ok, key=lambda c: (c["own_hp"], -c["loss"]))


def enigma_deficit_pick(entries, best_gtp, limit, max_loss=ENIGMA_DEFICIT_MAX_LOSS, semi_forced=False, hard_mode=False):
    """序盤の劣勢（難解＋13/19路 `opening_deficit_*`）で打つ手を選ぶ純関数。返り値 (pick | None, guarded)。

    entries は子局面で検証済みの {"gtp", "loss", "lead"（正しく応じられた後のリード）, "own_hp", "e", "find"}（最善手を含む）。
    資格は全部 AND: 損が [ENIGMA_DEFICIT_MIN_LOSS, max_loss]、lead >= −limit、9段 humanPolicy が
    ENIGMA_DEFICIT_MIN_HP 以上（損に見合う難しい手なら、損 ENIGMA_DEFICIT_HARD_MAX_LOSS まで ENIGMA_DEFICIT_HARD_MIN_HP 以上）。最善手が 9段の本命
    （ENIGMA_DEFICIT_CLEAR_HP 以上）の手番では、ENIGMA_DEFICIT_CLEAR_MIN_HP 未満の手を外す（guarded に返す＝ログ用）。
    順位は 損 + ENIGMA_DEFICIT_E_WEIGHT × E の最大。最善手が大きい罠（E >= ENIGMA_DEFICIT_BEST_TRAP_E）なら (None, [])。
    semi_forced=True（forced_hp_guard 引き上げ時、best の hp が [0.70, forced_hp_guard)）では、
    hp >= 3%・find <= 0.45・E >= max(0.4, 0.75 * min(best_E, 4.0))（最善手の E < 0.5 なら E の条件なし）を満たす手だけ残す
    （第3世代 Task A で 10%・0.35・0.8 から）。
    リードの多さでは止めない（大きいリードが縮むのも狙い＝ユーザーの決定 2026-12-19）。境界は inclusive。spec 2026-12-19-enigma-opening-deficit-design.md。
    hard_mode=True（レポート引き下げ ON・第2世代 Task 3）は資格を通った手をさらに絞り、順位を変える:
      - 最善手の E が [ENIGMA_DEFICIT_REPORT_KEEP_E, ENIGMA_DEFICIT_BEST_TRAP_E) なら E >= 0.70 × 最善手 かつ
        find_hp <= max(0.35, 最善手 + 0.05) の手だけ（中くらいの罠を甘い損手で潰さない）
      - find_hp >= 0.50 の手は E >= 1.5 のときだけ（受けやすい損な手で劣勢を作らない）
      - 順位は 損 × (1 − 0.70 × find_hp) + 0.90 × E の最大。残らなければ (None, guarded)＝通常の罠探索へ
    設計書の「第2優先プール mild_ok（損 <= 2.5 かつ find_hp < 0.50）」は上の 2 つ目を通る手の部分集合＝上で何も残らない手番では
    必ず空なので持たない（2026-12-21 確認）。hard_mode=False（既定）は従来とビット同一。
    hard_mode=True は資格の hp の下限も下げる（第3世代 Task B・spec 2026-12-21-enigma-plus-v3-competitive-lowering-design.md §4.1(b)）:
    通常 4%（旧 10%）・難しい手 2.5%（旧 5%・E >= max(0.5, 0.20 × 損, 最善手の E)・損は max_loss まで〈旧 6 目〉）・
    最善手が 9段の本命（50% 以上）の手番の下限 4%（旧 15%・半強制帯は 3%）。
    """
    best = next((c for c in entries if c["gtp"] == best_gtp), None)
    if best is None or best["e"] >= ENIGMA_DEFICIT_BEST_TRAP_E:
        return None, []
    eps = 1e-9
    if hard_mode:
        min_hp, hard_min_hp = ENIGMA_DEFICIT_REPORT_MIN_HP, ENIGMA_DEFICIT_REPORT_HARD_MIN_HP
        hard_max_loss, hard_e_ratio = max_loss, ENIGMA_DEFICIT_REPORT_HARD_E_RATIO
        clear_min_hp = ENIGMA_REPORT_SEMI_FORCED_MIN_HP if semi_forced else ENIGMA_DEFICIT_REPORT_CLEAR_MIN_HP
    else:
        min_hp, hard_min_hp = ENIGMA_DEFICIT_MIN_HP, ENIGMA_DEFICIT_HARD_MIN_HP
        hard_max_loss, hard_e_ratio = ENIGMA_DEFICIT_HARD_MAX_LOSS, ENIGMA_DEFICIT_HARD_E_RATIO
        clear_min_hp = ENIGMA_DEFICIT_CLEAR_MIN_HP

    def hard(c):
        return (
            c["own_hp"] >= hard_min_hp - eps
            and c["loss"] <= hard_max_loss + eps
            and c["find"] <= ENIGMA_DEFICIT_HARD_MAX_FIND + eps
            and c["e"] >= max(0.5, hard_e_ratio * c["loss"], best["e"]) - eps
        )

    ok = [
        c for c in entries
        if c["gtp"] not in (best_gtp, "pass")
        and ENIGMA_DEFICIT_MIN_LOSS - eps <= c["loss"] <= max_loss + eps
        and c["lead"] >= -limit - eps
        and (c["own_hp"] >= min_hp - eps or hard(c))
    ]
    if semi_forced:
        # 最善手が罠でない手番は最小 E を課さない（第3世代 Task A）
        min_e = (
            0.0 if best["e"] < ENIGMA9_NATURAL_TRAP_E
            else max(ENIGMA_REPORT_SEMI_FORCED_MIN_E, ENIGMA_REPORT_SEMI_FORCED_E_RATIO * min(best["e"], 4.0))
        )
        ok = [
            c for c in ok
            if c["own_hp"] >= ENIGMA_REPORT_SEMI_FORCED_MIN_HP - eps
            and c["find"] <= ENIGMA_REPORT_SEMI_FORCED_MAX_FIND + eps
            and c["e"] >= min_e - eps
        ]
    guarded = []
    if best["own_hp"] >= ENIGMA_DEFICIT_CLEAR_HP - eps:
        guarded = [c for c in ok if c["own_hp"] < clear_min_hp - eps]
        ok = [c for c in ok if c["own_hp"] >= clear_min_hp - eps]
    if not hard_mode:
        return max(ok, key=lambda c: c["loss"] + ENIGMA_DEFICIT_E_WEIGHT * c["e"], default=None), guarded
    if best["e"] >= ENIGMA_DEFICIT_REPORT_KEEP_E - eps:
        keep_find = max(ENIGMA_DEFICIT_REPORT_KEEP_FIND, best["find"] + ENIGMA_DEFICIT_REPORT_KEEP_FIND_SLACK)
        ok = [
            c for c in ok
            if c["e"] >= ENIGMA_DEFICIT_REPORT_KEEP_E_RATIO * best["e"] - eps and c["find"] <= keep_find + eps
        ]
    ok = [c for c in ok if c["find"] < ENIGMA_DEFICIT_REPORT_EASY_FIND or c["e"] >= ENIGMA_DEFICIT_REPORT_EASY_E - eps]
    return max(
        ok,
        key=lambda c: c["loss"] * (1.0 - ENIGMA_DEFICIT_REPORT_FIND_DISCOUNT * min(1.0, c["find"]))
        + ENIGMA_DEFICIT_REPORT_E_WEIGHT * c["e"],
        default=None,
    ), guarded


def enigma_deficit_swap_pick(entries, best_gtp, max_loss=ENIGMA_DEFICIT_MAX_LOSS):
    """最善手の差し替え（難解＋13/19路・序盤の劣勢の窓の中）で、最善手の代わりに打つ手を返す純関数（無ければ None）。

    entries は `enigma_deficit_pick` と同じ。9段 humanPolicy が ENIGMA_DEFICIT_MIN_HP 以上（最善手が 9段の本命なら
    ENIGMA_DEFICIT_CLEAR_MIN_HP 以上）の手のうち、次のどちらかを満たす手から、E − max(0, 損) が最大の手と
    ENIGMA_DEFICIT_MIN_LOSS 以内の差の中で 9段がいちばん打つ手を返す:
      - ほぼ損が無く（損 < ENIGMA_DEFICIT_MIN_LOSS）、E − 損 が最善手の E 以上。最善手が罠でない（E < ENIGMA9_NATURAL_TRAP_E）
        なら E が ENIGMA9_MIN_DELTA_E まで下がってもよい
      - 最善手もその手も大きい罠（E >= ENIGMA_DEFICIT_BEST_TRAP_E）で、受けにくさが残り（find <= ENIGMA_DEFICIT_SWAP_MAX_FIND・
        E が最善手の ENIGMA_DEFICIT_SWAP_E_RATIO 倍以上）、損 <= ENIGMA_DEFICIT_SWAP_LOSS（リードが
        ENIGMA_DEFICIT_SWAP_WINNING_LEAD 以上なら ENIGMA_DEFICIT_SWAP_WINNING_LOSS と max_loss の小さい方）
    最善手が 9段のほぼ必ず打つ手（ENIGMA9_NATURAL_FORCED_HP 以上）なら替えない。境界は inclusive。
    """
    eps = 1e-9
    best = next((c for c in entries if c["gtp"] == best_gtp), None)
    if best is None or best["own_hp"] >= ENIGMA9_NATURAL_FORCED_HP:
        return None
    trap_e = max(ENIGMA_DEFICIT_BEST_TRAP_E, ENIGMA_DEFICIT_SWAP_E_RATIO * best["e"]) - eps
    winning = best["lead"] >= ENIGMA_DEFICIT_SWAP_WINNING_LEAD - eps
    trap_loss = min(ENIGMA_DEFICIT_SWAP_WINNING_LOSS, max_loss) if winning else ENIGMA_DEFICIT_SWAP_LOSS
    min_hp = ENIGMA_DEFICIT_CLEAR_MIN_HP if best["own_hp"] >= ENIGMA_DEFICIT_CLEAR_HP - eps else ENIGMA_DEFICIT_MIN_HP

    def free(c):
        no_trap = best["e"] < ENIGMA9_NATURAL_TRAP_E and c["e"] >= best["e"] - ENIGMA9_MIN_DELTA_E - eps
        return c["loss"] < ENIGMA_DEFICIT_MIN_LOSS and (no_trap or c["e"] - c["loss"] >= best["e"] - eps)

    def trap(c):
        hard = min(best["e"], c["e"]) >= trap_e and c["find"] <= ENIGMA_DEFICIT_SWAP_MAX_FIND + eps
        return hard and c["loss"] <= trap_loss + eps

    ok = [
        c for c in entries
        if c["gtp"] not in (best_gtp, "pass") and c["own_hp"] >= min_hp - eps and (free(c) or trap(c))
    ]
    value = {c["gtp"]: c["e"] - max(0.0, c["loss"]) for c in ok}
    top = max(value.values(), default=0.0) - ENIGMA_DEFICIT_MIN_LOSS - eps
    return max((c for c in ok if value[c["gtp"]] >= top), key=lambda c: c["own_hp"], default=None)


def enigma_live_report(nodes, player):
    """対局途中のノード列から、game_report と完全同一の式で player 側の評価レポートを集計する。

    対象は `n.move and not n.is_root and n.player == player` かつ `n.points_lost is not None`。
    該当手が 0 手なら None。
    """
    n_moves = 0
    top1 = 0
    loss_sum = 0.0
    wt_num = 0.0
    wt_den = 0.0
    for n in nodes:
        if not n.move or n.is_root or n.player != player:
            continue
        pl = n.points_lost
        if pl is None:
            continue
        pl = max(0, pl)
        cands = n.parent.candidate_moves
        filtered_cands = [d for d in cands if d["order"] < ADDITIONAL_MOVE_ORDER and "prior" in d]
        weight = min(
            1.0,
            sum([max(d["pointsLost"], 0) * d["prior"] for d in filtered_cands])
            / (sum(d["prior"] for d in filtered_cands) or 1e-6),
        )
        adj_weight = max(0.05, min(1.0, max(weight, pl / 4)))
        n_moves += 1
        loss_sum += pl
        wt_num += pl * adj_weight
        wt_den += adj_weight
        if n.parent.analysis_complete and cands:
            top1 += int(cands[0]["move"] == n.move.gtp())
    if n_moves == 0:
        return None
    wt_loss = wt_num / (wt_den or 1e-6)
    return {
        "moves": n_moves,
        "top1_count": top1,
        "top1_rate": top1 / n_moves,
        "wt_loss": wt_loss,
        "accuracy": 100.0 * (0.75 ** wt_loss),
        "mean_loss": loss_sum / n_moves,
    }


def enigma_inject_human_candidates(
    existing_gtps, best_gtp, own_hp_of, board_size, board=None,
    min_hp=ENIGMA_REPORT_INJECT_MIN_HP, top_k=ENIGMA_REPORT_INJECT_TOP_K,
):
    """通常解析プールに居ない 0 visit の 9段候補（own_hp >= min_hp）を上位 top_k 手まで注入する。

    合法判定は KataGo humanPolicy の -1 マスク（`enigma9_hp_lookup` が 0.0 へクランプ）を使う。
    `board`（`board[y][x]` が None なら空点）が渡された場合のみ盤面配列でも空点を確認する。
    """
    if top_k <= 0:
        return []
    skip = set(existing_gtps) | {best_gtp, "pass"}
    eps = 1e-9
    bx, by = board_size
    picked = []
    for y in range(by):
        for x in range(bx):
            gtp = Move((x, y)).gtp()
            if gtp in skip:
                continue
            if board is not None and board[y][x] is not None:
                continue
            hp = own_hp_of(gtp)
            if hp >= min_hp - eps:
                picked.append((hp, gtp))
    picked.sort(key=lambda t: (-t[0], t[1]))
    return [{"gtp": gtp, "loss": 0.0, "visits": 0, "injected": True} for _, gtp in picked[:top_k]]


def enigma_surplus_cap(lead, surplus_max_loss, surplus_reserve, *, in_yose=False, cap=None, aim_jigo=False):
    """余剰リードの罠に 1 手で払ってよい損の上限（目）。0.0 = 使わない（OFF・リード不明・余剰なし）。

    余剰 = lead − surplus_reserve（確保ライン）。上限 = min(天井, max(ENIGMA_REPORT_SURPLUS_MIN_CAP, 余剰 × 割合), 余剰)。
    割合はヨセ前 ENIGMA_REPORT_SURPLUS_RATE・ヨセ ENIGMA_REPORT_SURPLUS_YOSE_RATE。天井は surplus_max_loss だが、余剰 ×
    ENIGMA_REPORT_SURPLUS_DYN_SHARE がそれを超える超大差では最大 ENIGMA_REPORT_SURPLUS_DYN_MULT 倍まで上げる
    （19路 12 目ならリード 58 目超から・82 目で 18 目）。aim_jigo なら cap で頭打ち。
    対局中の正確度が目標に届いたかでは絞らない（2026-12-21 第2世代。旧版は届いた後 2.5 目に閉じていた＝19路の実戦では
    手番の 35% が届いた後で、強い罠まで止まっていた。届いた後の違いは `enigma_report_fallback_pick` の順位だけ）。
    """
    eps = 1e-9
    if lead is None or not surplus_max_loss or surplus_max_loss <= 0:
        return 0.0
    surplus = lead - surplus_reserve
    if surplus <= eps:
        return 0.0
    ceiling = max(
        surplus_max_loss,
        min(ENIGMA_REPORT_SURPLUS_DYN_MULT * surplus_max_loss, ENIGMA_REPORT_SURPLUS_DYN_SHARE * surplus),
    )
    rate = ENIGMA_REPORT_SURPLUS_YOSE_RATE if in_yose else ENIGMA_REPORT_SURPLUS_RATE
    surplus_cap = min(ceiling, max(ENIGMA_REPORT_SURPLUS_MIN_CAP, surplus * rate), surplus)
    if aim_jigo and cap is not None:
        surplus_cap = min(surplus_cap, max(0.0, cap))
    return surplus_cap


def enigma_surplus_probe_picks(candidates, best_gtp, taken, cap, surplus_cap, own_hp_of, min_wr,
                               k=ENIGMA_REPORT_SURPLUS_PROBES, min_hp=ENIGMA_REPORT_SURPLUS_HARD_HP):
    """余剰リードの罠の在庫を足す追加プローブ: 生 loss が通常上限 cap の外で surplus_cap + 余裕 以内の手を k 手まで返す。

    通常の候補は生 loss <= cap で足切りするので、ヨセ（cap = max_loss）などでは差し替えの出口が許す余剰リードの罠を
    9段候補の注入（hp 上位 4 手）に入った手しか検証していなかった。対象は最善手・pass・taken（すでに調べる手）以外で
    cap < 生 loss <= surplus_cap + ENIGMA_REPORT_SURPLUS_PROBE_MARGIN、生の勝率 >= min_wr（生の値は打つ側に楽観的なので
    足切りは安全側）、9段 hp >= ENIGMA_REPORT_SURPLUS_HARD_HP（出口の下限に届かない手は調べない）。
    選び方は hp の高い順に半分（切り上げ）、残りを生 loss の範囲で等間隔（`_enigma9_spread_picks`）。surplus_cap <= cap なら []。
    """
    k = int(k or 0)
    eps = 1e-9
    if k <= 0 or not candidates or surplus_cap <= cap + eps:
        return []
    hi = surplus_cap + ENIGMA_REPORT_SURPLUS_PROBE_MARGIN
    band = [
        c for c in candidates
        if c["gtp"] not in (best_gtp, "pass") and c["gtp"] not in taken
        and cap < c["loss"] <= hi + eps
        and (c.get("wr") is None or c["wr"] >= min_wr - eps)
        and own_hp_of(c["gtp"]) >= min_hp - eps
    ]
    picks = sorted(band, key=lambda c: (-own_hp_of(c["gtp"]), c["loss"], c["gtp"]))[: (k + 1) // 2]
    got = {c["gtp"] for c in picks}
    rest = sorted((c for c in band if c["gtp"] not in got), key=lambda c: (c["loss"], c["gtp"]))
    return picks + _enigma9_spread_picks(rest, k - len(picks))


def enigma_report_keep_trap(entries, best_gtp, trap_keep=None):
    """勝勢の差し替え（罠の条件を外した `enigma9_natural_pick`）に渡す前に、最善手の罠を壊す手を落とす（最善手は残す）。

    最善手の E が ENIGMA9_NATURAL_TRAP_E 以上なら、E >= ENIGMA_REPORT_SURPLUS_E_RATIO × best_E かつ
    find_hp <= max(ENIGMA_REPORT_KEEP_FIND, 最善手の find_hp + ENIGMA_REPORT_KEEP_FIND_SLACK) の手だけ残す。最善手が罠でない・
    最善手のエントリが無いなら entries をそのまま返す。レポート引き下げ ON のときだけ使う（OFF はビット同一）。
    trap_keep（既定 `ENIGMA_REPORT_TRAP_KEEP`＝上の値）で盤ごとに変える: 13路（`ENIGMA_REPORT_TRAP_KEEP_13`）は要求 E が
    0.5 × min(best_E, 2.5)、find_hp 上限が min(0.50, max(0.45, 最善手 + 0.05))、加えて E >= 0.30 かつ find_hp <= 0.25 の手も残す。
    根拠（実戦の同じ局面の比較・2026-12-21）: 自然な手への差し替えのうち 19路 28 手中 15 手・13路 18 手中 5 手が、最善手の
    E >= 1 の罠を 0.7 倍未満に下げていた（全部リード 10 目以上＝勝勢の差し替え。19路は平均 E 1.90 → 0.63）。
    """
    tk = trap_keep or ENIGMA_REPORT_TRAP_KEEP
    best = next((c for c in entries if c["gtp"] == best_gtp), None)
    if best is None or best["e"] < ENIGMA9_NATURAL_TRAP_E:
        return list(entries)
    eps = 1e-9
    min_e = tk["ratio"] * min(best["e"], tk["e_cap"])
    max_find = min(tk["keep_find_max"], max(tk["keep_find"], best["find"] + ENIGMA_REPORT_KEEP_FIND_SLACK))
    abs_e, abs_find = tk["abs_e"], tk["abs_find"]
    return [
        c for c in entries
        if c["gtp"] == best_gtp
        or (c["e"] >= min_e - eps and c["find"] <= max_find + eps)
        or (abs_e is not None and c["e"] >= abs_e - eps and c["find"] <= abs_find + eps)
    ]


def enigma_report_fallback_pick(
    entries, best_gtp, *, lead, target=2.0, in_yose=False, min_wr=0.0,
    surplus_max_loss=0.0, forced_hp_guard=ENIGMA9_NATURAL_FORCED_HP,
    need_acc_drop=False, min_own_hp=0.0, cap=None, aim_jigo=False,
    surplus_reserve=ENIGMA_REPORT_SURPLUS_RESERVE, trap_keep=None,
):
    """難解＋13/19路のレポート引き下げ出口: 自然さと受けにくさを保ったまま最善手一致率・正確度を下げる1手を選ぶ。

    entries は子局面検証済みの dict 列（`gtp`, `loss`, `e`, `find`, `own_hp` と任意の `lead_after`, `wr_after`, `prox`）。
    `forced_hp_guard` 以上の本命手番は見送り、`[0.70, forced_hp_guard)` の半強制帯では
    `find <= 0.35`, `E >= max(0.8, 0.75 * best_E)`, `own_hp >= 10%`（`prox >= 0.5` なら 6%）のみ許可する。
    **罠を壊さない（全分岐共通・2026-12-21 第2世代）**: 最善手の E が ENIGMA9_NATURAL_TRAP_E（0.5）以上なら差し替え先の
    E >= ENIGMA_REPORT_SURPLUS_E_RATIO（0.7）× best_E（頭打ちなし）。0.5 未満なら E >= best_E − ENIGMA9_MIN_DELTA_E かつ
    find_hp <= ENIGMA_REPORT_EASY_FIND（0.5）。旧版は 0.6 × min(best_E, 4) などで、実戦の同じ局面の比較で出口の 19路 6 手・
    13路 6 手が最善手の E >= 1 の罠を 0.7 倍未満に下げていた。
    余剰リード（`lead > surplus_reserve`）かつ `surplus_max_loss > 0` では、残りリード >= surplus_reserve（ヨセは `>= target` も）を
    守って `enigma_surplus_cap` までの自然な強い罠を許可する。`need_acc_drop=True` のときは分母希釈を超える
    `loss >= 3.5` の強い罠を、False（正確度が目標に届いた後）は損の少ない手を優先する（違うのは順位だけ）。
    **第3世代 Task A（spec 2026-12-21-enigma-plus-v3-competitive-lowering-design.md §4.2・§4.3）**:
      - 分岐 (1b): (1) の大罠（E >= min_surplus_e）が無くても、余剰リードの範囲（loss <= surplus_cap・残りリード >= surplus_reserve）で
        hp >= 4%（find <= 0.25 なら 2.5%）・find <= max(0.45〈半強制帯 0.40〉, min(0.5, 最善手の find_hp)) の手を許す
        （罠を壊さない条件と受けやすい手の禁止は全分岐共通で通過済み）
      - need_acc_drop かつ持碁狙いでないヨセは、着手後リードの下限を min(target, ENIGMA_REPORT_YOSE_LOW_TARGET) に下げる
      - 半強制帯の最小 E は最善手が罠の手番だけ（罠でなければ 0）
    trap_keep（既定 `ENIGMA_REPORT_TRAP_KEEP`）で罠の条件を盤ごとに変える。13路（`ENIGMA_REPORT_TRAP_KEEP_13`）は
    要求 E = 0.5 × min(best_E, 2.5)（余剰リードの罠と救済の下限 1.0・半強制帯も同じ比率）、受けやすい手の禁止は最善手が罠の
    手番にも掛ける（find_hp <= max(0.5, 最善手の find_hp)）。19路（`ENIGMA_REPORT_TRAP_KEEP_19`）は要求 E = 0.6 × min(best_E, 3.0)
    （半強制帯 0.65 倍・下限 1.0）で同じく受けやすい手を禁止する。trap_keep=None は上の説明どおり（Task 1 の値）。
    """
    eps = 1e-9
    best = next((c for c in entries if c["gtp"] == best_gtp), None)
    if best is None:
        return None
    best_hp = best.get("own_hp") or 0.0
    if best_hp >= forced_hp_guard - eps:
        return None
    semi_forced = best_hp >= ENIGMA9_NATURAL_FORCED_HP - eps
    best_e = best["e"]
    best_is_trap = best_e >= ENIGMA9_NATURAL_TRAP_E - eps
    tk = trap_keep or ENIGMA_REPORT_TRAP_KEEP
    ratio, capped_e = tk["ratio"], min(best_e, tk["e_cap"])
    keep_e = ratio * capped_e if best_is_trap else best_e - ENIGMA9_MIN_DELTA_E
    check_easy = tk["easy_find_follows_best"] or not best_is_trap
    easy_find = (
        max(ENIGMA_REPORT_EASY_FIND, best["find"]) if tk["easy_find_follows_best"] else ENIGMA_REPORT_EASY_FIND
    )
    lead_val = best.get("lead_after") if lead is None else lead
    surplus_cap = enigma_surplus_cap(
        lead_val, surplus_max_loss, surplus_reserve, in_yose=in_yose, cap=cap, aim_jigo=aim_jigo
    )
    min_surplus_e = max(tk["min_e"], ratio * capped_e)
    # 半強制帯の最小 E: 最善手が罠でない手番は課さない（第3世代 Task A）
    min_semi_e = max(ENIGMA_REPORT_SEMI_FORCED_MIN_E, tk["semi_ratio"] * capped_e) if best_is_trap else 0.0
    # ヨセの着手後リードの下限: 正確度が目標に届いていない間（持碁狙いでない）は min(target, 1.0) に下げる（第3世代 Task A）
    yose_target = min(target, ENIGMA_REPORT_YOSE_LOW_TARGET) if (need_acc_drop and not aim_jigo) else target
    pay_margin = tk.get("pay_margin")  # 9路だけ: 余剰リードから払わない分岐で許す「損 − E」（None = 見ない）
    min_rescue_e = max(
        tk["min_e"] if best_e >= ENIGMA_DEFICIT_BEST_TRAP_E - eps else ENIGMA9_NATURAL_TRAP_E,
        ratio * capped_e,
    )
    ok = []
    for c in entries:
        gtp = c["gtp"]
        if gtp in (best_gtp, "pass"):
            continue
        loss = c["loss"]
        e = c["e"]
        find = c["find"]
        hp = c.get("own_hp") or 0.0
        la = c.get("lead_after")
        wr = c.get("wr_after")
        prox = c.get("prox") or 0.0
        if hp < min_own_hp - eps:
            continue
        if min_wr > 0 and wr is not None and wr < min_wr - eps:
            continue
        if in_yose and la is not None and la < yose_target - eps:
            continue
        # 罠を壊さない（全分岐共通）。最善手が罠でない手番も（13路は罠の手番も）、受けやすい手へは替えない
        if e < keep_e - eps or (check_easy and find > easy_find + eps):
            continue
        if semi_forced:
            hp_ok = (
                hp >= ENIGMA_REPORT_SEMI_FORCED_MIN_HP - eps
                or (hp >= ENIGMA_REPORT_SEMI_FORCED_LOCAL_HP - eps and prox >= 0.5 - eps)
            )
            if not (hp_ok and find <= ENIGMA_REPORT_SEMI_FORCED_MAX_FIND + eps and e >= min_semi_e - eps):
                continue
        qualifies = False
        # (1) 余剰リードを使った強い自然な罠（ヨセ含む・残りリード >= surplus_reserve を保証）
        if surplus_cap > 0 and loss <= surplus_cap + eps:
            natural_ok = (
                hp >= ENIGMA_REPORT_SURPLUS_MIN_HP - eps
                or (
                    hp >= ENIGMA_REPORT_SURPLUS_HARD_HP - eps
                    and find <= ENIGMA_REPORT_ABS_TRAP_MAX_FIND + eps
                    and e >= ENIGMA_REPORT_ABS_TRAP_E - eps
                )
            )
            lead_safe = la is None or la >= surplus_reserve - eps
            max_find = ENIGMA_REPORT_SEMI_FORCED_MAX_FIND if semi_forced else ENIGMA_REPORT_ABS_TRAP_MAX_FIND
            if natural_ok and lead_safe and e >= min_surplus_e - eps and find <= max_find + eps:
                qualifies = True
            # (1b) 余剰リードの受けにくい自然な手（第3世代 Task A）: 大罠が無い穏やかな中盤・ヨセでも余剰を吐き出す
            if not qualifies and lead_safe:
                hp_1b_ok = hp >= ENIGMA_REPORT_SURPLUS_1B_MIN_HP - eps or (
                    hp >= ENIGMA_REPORT_SURPLUS_HARD_HP - eps and find <= ENIGMA_REPORT_ABS_TRAP_MAX_FIND + eps
                )
                find_1b_cap = ENIGMA_REPORT_SURPLUS_1B_SEMI_MAX_FIND if semi_forced else ENIGMA_REPORT_SURPLUS_1B_MAX_FIND
                find_1b_ok = find <= max(find_1b_cap, min(ENIGMA_REPORT_EASY_FIND, best["find"])) + eps
                if hp_1b_ok and find_1b_ok:
                    qualifies = True
        within_cap = cap is None or loss <= cap + eps
        if pay_margin is not None and loss > e + pay_margin + eps:
            within_cap = False
        # (2) 橋渡し帯（0.5 <= best_E < 2.0）: 2.5 目までの罠・受けにくさを保つ手
        if (
            not qualifies and within_cap
            and 0.5 - eps <= best_e < ENIGMA_DEFICIT_BEST_TRAP_E - eps
            and loss <= ENIGMA_REPORT_MID_SWAP_LOSS + eps
        ):
            bridge_hp_ok = hp >= ENIGMA_REPORT_SURPLUS_MIN_HP - eps or (
                hp >= ENIGMA_REPORT_BRIDGE_HARD_HP - eps and find <= ENIGMA_REPORT_ABS_TRAP_MAX_FIND + eps
            )
            bridge_e_ok = e >= max(0.5, ratio * capped_e) - eps
            bridge_find_ok = find <= max(best["find"], ENIGMA_REPORT_ABS_TRAP_MAX_FIND) + eps
            if semi_forced:
                bridge_find_ok = find <= ENIGMA_REPORT_SEMI_FORCED_MAX_FIND + eps
            if bridge_hp_ok and bridge_e_ok and bridge_find_ok:
                qualifies = True
        # (3) 非人間的な最善手（own_hp < 10%）の救済
        if (
            not qualifies and within_cap
            and best_hp < ENIGMA_REPORT_SURPLUS_MIN_HP - eps
            and hp >= ENIGMA_REPORT_SURPLUS_MIN_HP - eps
        ):
            if loss <= ENIGMA_REPORT_MID_SWAP_LOSS + eps and (
                not best_is_trap or (e >= min_rescue_e - eps and find <= ENIGMA_REPORT_RESCUE_MAX_FIND + eps)
            ):
                qualifies = True
        # (4) 低罠度局面（best_E < 0.5）の自然な小損スワップ
        if (
            not qualifies and within_cap
            and not best_is_trap and loss <= 1.5 + eps and hp >= ENIGMA_REPORT_SURPLUS_MIN_HP - eps
        ):
            qualifies = True
        if qualifies:
            ok.append(c)
    if not ok:
        return None

    def _rank(c):
        s = c["e"] + 1.5 * min(c.get("own_hp") or 0.0, 0.5) - 0.5 * c["find"]
        if need_acc_drop and c["loss"] >= ENIGMA_REPORT_ACC_LOSS_FLOOR - eps:
            s += ENIGMA_REPORT_ACC_LOSS_BONUS * min(c["loss"], 8.0)
        elif not need_acc_drop:
            s -= 0.35 * max(0.0, c["loss"])
        return (s, -c["find"], c.get("own_hp") or 0.0)

    return max(ok, key=_rank)


def enigma_report_last_resort_pick(
    entries, best_gtp, *, lead, rule, forced_hp_guard=ENIGMA9_NATURAL_FORCED_HP, in_yose=False,
    yose_target=ENIGMA_REPORT_YOSE_LOW_TARGET, min_wr=0.0, min_own_hp=0.0,
):
    """9路のレポート引き下げの最後の差し替え: 最善手より失う見込みの目数（費用）がいちばん小さい手。無ければ None。

    費用 = 損 −（E − 最善手の E）。`rule`（`ENIGMA_REPORT_LAST_RESORT_9`）の上限の内側だけ。受けやすい手（find_hp > 0.5）・
    9段がほぼ打たない手（1% 未満）・`forced_hp_guard` 以上の本命手番は替えない。勝っているヨセは着手後リード
    `yose_target` を守る。entries は `enigma_report_fallback_pick` と同じ。
    """
    eps = 1e-9
    best = next((c for c in entries if c["gtp"] == best_gtp), None)
    if best is None or lead is None:
        return None
    best_hp = best.get("own_hp") or 0.0
    if best_hp >= forced_hp_guard - eps:
        return None
    semi = best_hp >= ENIGMA9_NATURAL_FORCED_HP - eps
    min_hp = max(rule["semi_min_hp"] if semi else rule["min_hp"], min_own_hp)
    max_find = rule["semi_max_find"] if semi else rule["max_find"]
    floor = max(rule["min_lead"], yose_target) if in_yose and lead > 0 else rule["min_lead"]
    ok = []
    for c in entries:
        if c["gtp"] in (best_gtp, "pass"):
            continue
        la, wr = c.get("lead_after"), c.get("wr_after")
        cost = c["loss"] - c["e"] + best["e"]
        if (
            la is None or la < floor - eps or (min_wr > 0 and wr is not None and wr < min_wr - eps)
            or (c.get("own_hp") or 0.0) < min_hp - eps or c["find"] > max_find + eps
            or c["loss"] > rule["max_loss"] + eps or cost > rule["max_cost"] + eps
        ):
            continue
        ok.append((cost, c["find"], -(c.get("own_hp") or 0.0), c["gtp"], c))
    return min(ok, key=lambda t: t[:4])[4] if ok else None


def enigma_terminal_swap(
    cands, player, human_policy, board_size, lead,
    forced_hp_guard=ENIGMA9_NATURAL_FORCED_HP, min_hp=ENIGMA_REPORT_TERMINAL_MIN_HP,
    min_visits=ENIGMA_REPORT_TERMINAL_MIN_VISITS,
):
    """終局帯（pass_loss < _AREA_PASS_MARGIN）で 0.05〜0.10 目損以内の自然な別手へ順序を入れ替える。

    loss <= 0.10 は accuracy の重み下限（0.05）未満のため wt_loss を希釈せず、top1 だけを下げる。
    子プローブ無しの生 loss を使うため、visits >= min_visits の候補だけを対象にする（VEIL_TERMINAL_MIN_VISITS と同基準）。
    該当があれば `(gtp, loss, hp)`、無ければ None。
    """
    pass_loss = enigma9_pass_loss(cands)
    if pass_loss is None or pass_loss >= _AREA_PASS_MARGIN or not cands:
        return None
    best_gtp = cands[0].get("move")
    if not best_gtp or best_gtp == "pass":
        return None
    hp_of = enigma9_hp_lookup(human_policy, board_size)
    eps = 1e-9
    if hp_of(best_gtp) >= forced_hp_guard - eps:
        return None
    max_loss = 0.10 if (lead is not None and lead >= 5.0) else 0.05
    ok = []
    for d in cands[1:]:
        gtp = d.get("move")
        if not gtp or gtp == "pass" or gtp == best_gtp:
            continue
        if d.get("visits", 0) < min_visits:
            continue
        loss = d.get("relativePointsLost", d.get("pointsLost"))
        if loss is None or loss > max_loss + eps:
            continue
        hp = hp_of(gtp)
        if hp >= min_hp - eps:
            ok.append((gtp, max(0.0, loss), hp))
    if not ok:
        return None
    return min(ok, key=lambda t: (-t[2], t[1], t[0]))


def enigma9_gamble_window(depth, until_move):
    """序盤の賭け罠（`<prefix>_gamble_until_move`）の窓の中か。0 以下で OFF。

    「N 手まで」＝対局の手数 depth が N 未満の手番（序盤の 9段委譲 `enigma9_opening_handoff` と同じ
    数え方）。スライダー値は float で来ることがあるので int に丸める。
    """
    n = int(until_move or 0)
    return n > 0 and depth < n


def enigma9_gamble_pick(scored, best_gtp, min_winrate, min_delta_e,
                        max_find=ENIGMA9_GAMBLE_MAX_FIND, cost_weight=ENIGMA9_GAMBLE_COST_WEIGHT):
    """賭け罠の資格がある挑戦者から1手選ぶ。返り値 (pick | None, qualifiers)。

    scored は `_generate_move` のスコアリング済みエントリ（検証済み損失 <= cap と通常の勝率フロアは
    通過済み）。資格は3条件の AND:
      - wr_after >= min_winrate（相手が最善で応じた場合の勝率＝子局面 root の検証値。無ければ不可）
      - E − 最善手の E >= min_delta_e（相手の期待損失を最善手より明確に多く買う＝本物の罠）
      - find <= max_find（十分な応手のうち最も見つけやすい手が 9 段の「本の手」でない）
    順位は u = ΔE − cost_weight × max(0, vloss)（同点は E 大 → vloss 小）。rarity 項は使わない
    ＝実測で reply_rare は E を与件にすると寄与ゼロ、own_rare 単独の外しは序盤では騙せていない
    （親 spec 追記12・2026-09-03）。最善手のエントリが無ければ比較の基準が無いので (None, [])。
    入力の dict は書き換えない（返す dict に d_e と u を足したコピー）。境界は inclusive。

    実測（2026-09-17・難解＋13路 18 局・手数<=35 の非消費モード 116 手番）: 既定値で資格ありは
    16 手番（約 0.9 回/局）、うち 10 手番は資格が 1 手だけ。選ばれる手は平均 vloss 0.89・ΔE 0.71、
    着手後勝率 35〜69%。現行の net 比較が同じ手を選ぶのは 4/16。「応じ損ねたら優勢（E > vloss）」
    まで満たす手は互角 59 手番中 1 手＝文字どおりの版は在庫なし、が緩和版にした理由。
    """
    best = next((c for c in scored if c["gtp"] == best_gtp), None)
    if best is None:
        return None, []
    eps = 1e-9
    qualifiers = []
    for c in scored:
        if c["gtp"] == best_gtp:
            continue
        wr = c.get("wr_after")
        if wr is None or wr < min_winrate - eps:
            continue
        d_e = c["e"] - best["e"]
        if d_e < min_delta_e - eps:
            continue
        find = c.get("find")
        if find is None or find > max_find + eps:
            continue
        qualifiers.append({**c, "d_e": d_e, "u": d_e - cost_weight * max(0.0, c["loss"])})
    if not qualifiers:
        return None, []
    return max(qualifiers, key=lambda c: (c["u"], c["e"], -c["loss"])), qualifiers


def enigma9_fooled_punish(replies, hp_of, adequate_loss=ENIGMA9_ADEQUATE_LOSS, punish_cap=ENIGMA9_PUNISH_CAP):
    """相手が罠に引っかかった場合の期待損失 (e_fooled, p_fooled) を返す。

    e_fooled = 「十分でない応手（損失 > adequate_loss）」だけの humanSL 重みつき平均損失（1 応手
    punish_cap 目で cap）。E（`enigma9_expected_punish`）は正しく応じた場合（損失 0）も平均に含むので、
    「引っかかったらどこまで戻るか」を測るには薄まる。p_fooled はその応手の hp 質量の割合（ログ用。
    find_hp < 0.2 帯のモデル値は過大＝予測 0.94 → 実現 0.60〜0.72・2026-09-03）。
    十分でない応手が無い・hp 質量が 0 なら (0.0, 0.0)。
    """
    total = sum(hp_of(r["gtp"]) for r in replies)
    if total <= 0.0:
        return 0.0, 0.0
    bad = [(hp_of(r["gtp"]), r["loss"]) for r in replies if r["loss"] > adequate_loss]
    bad_mass = sum(h for h, _ in bad)
    if bad_mass <= 0.0:
        return 0.0, 0.0
    return sum(h * min(loss, punish_cap) for h, loss in bad) / bad_mass, bad_mass / total


def enigma9_overdraft_window(deficit, in_yose, cost_weight, lead, cap, large_cap, upper=None,
                             factor=ENIGMA9_OVERDRAFT_CEILING_FACTOR):
    """捨て身の罠の窓。開いていれば (over_cap, ceiling)、閉じていれば None。

    条件（全部 AND）: deficit > 0 ／ ヨセ前 ／ 消費モード（cost_weight < 1＝余剰リード > max_loss）／
    lead が取れている ／ over_cap = min(lead + deficit, ceiling) が通常上限 cap を超える ／
    upper（資格の帯の上端）が渡されたら lead − ceiling < upper＝天井まで払えば帯に届く。
    最後の条件が無いと大差の手番（実戦ログ 2026-09-18: リード 12 目以上の 55 手番）でも窓が開き、
    資格が原理的に出ない候補を 115 手プローブしていた（判定は変わらないが 1 手番 +0.3〜0.5 秒の無駄）。
    ceiling = max(cap, factor × large_cap) は 1 手の損失の天井。消費モードに限るのは実測
    （2026-09-18・13路 18 局）でリード 3.5 目以下の 126 手番に資格のある罠が 0 件だったため。
    """
    d = float(deficit or 0.0)
    if d <= 0.0 or in_yose or cost_weight >= 1.0 or lead is None:
        return None
    ceiling = max(cap, factor * large_cap)
    over_cap = min(lead + d, ceiling)
    if over_cap <= cap + 1e-9:
        return None
    if upper is not None and lead - ceiling >= upper:
        return None
    return over_cap, ceiling


def enigma9_overdraft_probe_picks(candidates, best_gtp, taken, lo, hi, k,
                                  trusted_visits=ENIGMA9_TRUSTED_VISITS):
    """捨て身の罠の追加プローブ対象を k 手まで返す。

    生 loss が (lo, hi] の候補（最善手・pass・taken＝通常の shortlist を除く）から、信頼できる候補
    （visits >= trusted_visits）を loss 昇順で等間隔に k 手、足りなければ浅い候補を visits 多い順で
    埋める（`enigma9_shortlist_spread` の追加分と同じ規則）。プローブ前に罠を見分ける特徴は無い
    （実測: own_hp・visits・生 loss のどれも資格を予測しない）ので等間隔に撒く。
    """
    k = int(k or 0)
    if k <= 0:
        return []
    band = [
        c for c in candidates
        if c["gtp"] != best_gtp and c["gtp"] != "pass" and c["gtp"] not in taken and lo < c["loss"] <= hi
    ]
    trusted = sorted(
        [c for c in band if c.get("visits", 0) >= trusted_visits],
        key=lambda c: (c["loss"], -c.get("visits", 0)),
    )
    shallow = sorted(
        [c for c in band if c.get("visits", 0) < trusted_visits],
        key=lambda c: (-c.get("visits", 0), c["loss"]),
    )
    picks = _enigma9_spread_picks(trusted, k)
    if len(picks) < k:
        picks += shallow[: k - len(picks)]
    return picks


def enigma9_overdraft_pick(over_scored, deficit, upper, min_fooled_lead, ceiling,
                           max_find=ENIGMA9_OVERDRAFT_MAX_FIND):
    """捨て身の罠の資格がある候補から1手選ぶ。返り値 (pick | None, qualifiers)。

    over_scored は「検証済み損失が通常上限 cap を超えた」候補のスコアリング済みエントリ。資格は全部 AND:
      - loss <= ceiling（1 手の損失の天井）
      - −deficit <= lead_after < upper（正しく応じられた後のリード。上端だけ exclusive）
      - find <= max_find（十分な応手のうち最も見つけやすい手が 9 段の「本の手」でない）
      - lead_after + e_fooled >= min_fooled_lead（引っかかった場合に残るリード）
    順位は u = lead_after + E（相手の応手分布で見た期待リード）最大、同点は lead_after 大。
    入力の dict は書き換えない（返す dict に fooled_lead と u を足したコピー）。

    実測（2026-09-18・13路 18 局・消費モード 182 手番・12 プローブ）: 既定（必ずマイナス・下限 2 目）で
    資格ありは 23 手番＝1.28 回/局（6 プローブ換算 0.82 回/局）、うち 17 手番は資格が 1 手だけ。
    選ばれる手は中央値 vloss 8.4・応じられたら −0.48・引っかかれば +3.3、E − vloss は −4.25
    ＝期待値では毎回損をする演出用のオプション。
    """
    eps = 1e-9
    qualifiers = []
    for c in over_scored:
        la = c.get("lead_after")
        if la is None or la < -deficit - eps or la >= upper:
            continue
        if c["loss"] > ceiling + eps:
            continue
        find = c.get("find")
        if find is None or find > max_find + eps:
            continue
        fooled_lead = la + c.get("e_fooled", 0.0)
        if fooled_lead < min_fooled_lead - eps:
            continue
        qualifiers.append({**c, "fooled_lead": fooled_lead, "u": la + c["e"]})
    if not qualifiers:
        return None, []
    return max(qualifiers, key=lambda c: (c["u"], c["lead_after"])), qualifiers


def enigma9_underdog_window(depth, until_move, deficit, in_yose, lead, cap, large_cap, upper,
                            factor=ENIGMA9_UNDERDOG_CEILING_FACTOR):
    """劣勢演出の罠の窓。開いていれば (over_cap, ceiling)、閉じていれば None。

    条件（全部 AND）: until_move > 0 かつ depth < until_move（賭け罠の窓と同じ数え方）／ deficit > 0 ／
    ヨセ前 ／ lead が取れている ／ lead > upper（既に帯の上端以下＝劣勢の手番では開かない＝通常の選択で
    挽回する。回数の上限もこれが兼ねる）／ lead − ceiling < upper（天井まで払えば帯に届く）。
    ceiling = max(cap, factor × large_cap) は 1 手の損失の天井、over_cap = min(lead + deficit, ceiling)。

    捨て身の罠の窓（`enigma9_overdraft_window`）と違い cost_weight を見ない＝消費モードでない小差の
    リードでも開く。実測（2026-11-17・13路 18 局の反実仮想の再集計・手数 < 50・天井 10）: 資格のある罠
    26 手番のうち 15 がリード 1〜5 目（消費モードの外になりうる帯）、リード 1 目以下は 35 手番で 0 件。
    over_cap が cap 以下でも開く（帯が通常上限の内側に収まる小差の手番＝通常の候補から資格を探す）。
    """
    n = int(until_move or 0)
    d = float(deficit or 0.0)
    if n <= 0 or depth >= n or d <= 0.0 or in_yose or lead is None:
        return None
    if lead <= upper:
        return None
    ceiling = max(cap, factor * large_cap)
    if lead - ceiling >= upper:
        return None
    return min(lead + d, ceiling), ceiling


def enigma9_underdog_probe_picks(candidates, best_gtp, taken, lo, hi, k, hp_of=None, min_hp=0.0):
    """劣勢演出の罠の追加プローブ対象を k 手まで返す。

    生 loss が (lo, hi] の候補（最善手・pass・taken＝通常の shortlist を除く）を loss 昇順（同着は visits
    多い順）に並べ、visits を問わず等間隔（両端を含む）に k 手。捨て身の罠の `enigma9_overdraft_probe_picks`
    （信頼できる候補を等間隔 → 残りは浅い候補を visits 多い順・loss 安い順）は使わない: 資格のある罠の
    大半は visits 1 の浅い候補で（反実仮想の再集計 45 手中 35）、生 loss はリード + 0.4 目あたりを中心に
    リード − 0.9〜+1.6 目へ散らばるのに、浅い候補を安い順に埋めると帯の下端に固まる（実局面 2026-11-17:
    `004112`@18 は 6 手とも生 loss 2.79〜2.88、`211800`@28 は帯の上 3.4 目ぶんを 1 手も調べなかった）。
    hp_of と min_hp > 0 を渡すと（束 ON のときだけ）、自手の 9段 humanPolicy が min_hp 未満の手を帯から除く
    ＝9段がほぼ打たない手にプローブ枠を使わない。既定（hp_of=None）は従来とビット同一。
    """
    k = int(k or 0)
    if k <= 0:
        return []
    floor = hp_of is not None and min_hp > 0.0
    band = sorted(
        [
            c for c in candidates
            if c["gtp"] != best_gtp and c["gtp"] != "pass" and c["gtp"] not in taken and lo < c["loss"] <= hi
            and (not floor or hp_of(c["gtp"]) >= min_hp - 1e-9)
        ],
        key=lambda c: (c["loss"], -c.get("visits", 0)),
    )
    return _enigma9_spread_picks(band, k)


def enigma9_underdog_pick(entries, best_e, deficit, upper, min_fooled_lead, ceiling,
                          min_delta_e=ENIGMA9_UNDERDOG_MIN_DELTA_E, max_find=ENIGMA9_OVERDRAFT_MAX_FIND,
                          min_own_hp=0.0, nat_w=0.0):
    """劣勢演出の罠の資格がある候補から1手選ぶ。返り値 (pick | None, qualifiers)。

    資格は捨て身の罠（`enigma9_overdraft_pick`）の4条件（1 手の損失の天井・応じられた後のリードの帯・
    応手の見つけにくさ・引っかかった後のリード）に「E − 最善手の E >= min_delta_e」を足したもの。
    順位も同じ（応じられた後のリード + E 最大＝帯の中で最も浅く沈み、最も多く取り返す見込みの手）。
    entries は検証済み損失が通常上限を超えた候補と、上限の内側でスコアリング済みの挑戦者の両方
    （どちらも lead_after・e・e_fooled・find・loss を持つ）。最善手の E が無ければ基準が無いので (None, [])。
    ΔE の条件は「最善手自体がより大きい罠」の手番で損をして小さい罠を打つのを塞ぐ（反実仮想で
    条件なしなら資格 31 手番・うち 5 がこれ）。入力の dict は書き換えない。

    束 ON（終局レポート引き下げ）のときだけ呼び出し側が渡す 2 つ（既定 0＝従来とビット同一）:
      - min_own_hp: 自手の 9段 humanPolicy（own_hp）がこれ未満の手は資格を見ない（無ければ序盤の劣勢へ回る）
      - nat_w: 順位を u + nat_w × min(1, own_hp / ENIGMA_REPORT_NAT_HP_REF) にする（同じくらいの罠なら自然な手。
        Task 2 の擬装自然度と同じ尺度）。同点は従来どおり応じられた後のリードが大きいほう
    """
    if best_e is None:
        return None, []
    eps = 1e-9
    trap = [
        c for c in entries
        if c["e"] - best_e >= min_delta_e - eps and (min_own_hp <= 0.0 or c.get("own_hp", 0.0) >= min_own_hp - eps)
    ]
    pick, quals = enigma9_overdraft_pick(trap, deficit, upper, min_fooled_lead, ceiling, max_find=max_find)
    if pick is None or nat_w <= 0.0:
        return pick, quals
    return max(
        quals,
        key=lambda c: (c["u"] + nat_w * min(1.0, c.get("own_hp", 0.0) / ENIGMA_REPORT_NAT_HP_REF), c["lead_after"]),
    ), quals


@register_strategy(AI_ENIGMA_9)
class Enigma9Strategy(AIStrategy):
    """9路専用「難解」戦略。

    序盤〜中盤は、損失上限（既定 1.0 目・2 目未満に制限）と着手後勝率フロアの
    内側で「相手が正しく応じることが最も難しい手」へ積極的に外し、相手の
    研究した定跡・手筋の記憶を無効化する。難解さは E（humanSL 9段の応手分布で
    重みづけた相手の期待損失）＋十分な応手の見つけにくさ＋自手の意外さで測り、
    自分の損失を差し引いた正味で KataGo 最善手と比較する。攻め合いを1手差で
    制する形は「相手の並みの応手が大きく損をする」局面そのものなので E が
    自然に最上位へ押し上げる（安全条件＝損失 cap と勝率フロア（候補の探索値
    ＝相手最善応手込み）が「間違えなければ勝てる」を担保する）。

    ヨセ（手数 AND 未確定点で判定・sticky）は lead − target_score の余剰だけを
    外し予算にし、余剰が無ければ KataGo 最善手で 2 目勝ち〜持碁を確保しにいく。
    劣勢時に無理をする分岐は無い（最善手に倒れるだけ）＝「相手がほぼ最善で
    応じ切った対局は勝てなくてもよい」というモードの前提どおり。

    aim_jigo オプション（既定 OFF）は狙いを「持碁〜2目以内の負け」（優先度
    持碁 > 2目以内の負け > それ超の負け）に差し替える: target を
    ENIGMA9_JIGO_TARGET(-1.0) に固定し、勝率フロアの代わりに
    「cap <= lead − target＝着手後も target を割らない」を中盤にも課す
    （enigma9_aim_cap）。lead <= target なら最善手で維持/挽回。勝勢の余剰は
    既存の消費モード（per-move 損失は large_lead_max_loss で頭打ち・選択は
    難解さ net 最大）で削るので、大差でも露骨な大損失手は打たない。

    すべての分岐は「KataGo 最善手を打つ」に倒れる（フェイルセーフ＝外さない）。
    設計: docs/superpowers/specs/2026-08-10-enigma9-strategy-design.md

    13路版は `Enigma13Strategy`＝本クラスの盤サイズ・設定キー接頭辞・既定値だけを
    差し替えたサブクラス（選択パイプライン・消費モード・ヨセ予算・フェイルセーフは共通）。
    """

    BOARD_LEN = 9              # 対応する正方盤の一辺（それ以外の盤では常に最善手）
    KEY_PREFIX = "enigma9"     # 設定キーの接頭辞（GUI スライダーは盤サイズごとに独立）
    LABEL = "Enigma9"          # ai_thoughts に出す表示名
    SETTING_DEFAULTS = {       # settings に無いときの既定値（サブクラスで丸ごと差し替え）
        "max_loss": 1.0,
        "large_lead_max_loss": 5.0,
        "min_winrate": 0.3,
        "net_margin": 0.0,
        "endgame_move": 30,
        "unsettled_max": 8,
        "target_score": 2.0,
        "aim_jigo": False,
        "opening_humanstyle_moves": 0,   # 序盤 N 手を HumanStyle 9段で打つ（0=OFF）
        "locality_stddev": ENIGMA9_LOCALITY_STDDEV,   # 局所性 σ（0=OFF）。spec 2026-08-25-enigma-locality-design.md
        "locality_slack": ENIGMA9_LOCALITY_SLACK,    # 同点帯の幅（目相当）
        "gamble_until_move": 0,          # 序盤の賭け罠の窓（手数未満で発動・0=OFF）。spec 2026-09-17-enigma-gamble-design.md
        "gamble_min_winrate": 0.35,      # 賭け罠: 正しく応じられた場合の勝率の下限
        "gamble_min_delta_e": 0.5,       # 賭け罠: 罠とみなす E の上積み（目）
        "overdraft_deficit": 0.0,            # 捨て身の罠: 最大ビハインド（目・0=OFF）。spec 2026-09-18-enigma-overdraft-design.md
        "overdraft_answered_max": 0.0,       # 捨て身の罠: 応じられた後のリードの上限（0=必ずマイナス・99=目標差未満）
        "overdraft_min_fooled_lead": 2.0,    # 捨て身の罠: 引っかかった場合に残るリードの下限（目）
        "overdraft_probes": 6,               # 捨て身の罠: 追加プローブ数
        "underdog_until_move": 0,            # 劣勢演出の罠の窓（手数未満で発動・0=OFF）。spec 2026-11-17-enigma-underdog-design.md
        "underdog_deficit": 2.0,             # 劣勢演出の罠: 応じられた場合の最大ビハインド（目）
        "underdog_probes": 6,                # 劣勢演出の罠: 追加プローブ数
        "min_own_hp": 0.0,                   # 自然さの床: 外す先に要る 9段 humanPolicy の下限（0=OFF）。spec 2026-12-17-enigma-natural-floor-design.md
    }

    def _setting(self, suffix):
        return self.settings.get(f"{self.KEY_PREFIX}_{suffix}", self.SETTING_DEFAULTS[suffix])

    # True なら、劣勢でも罠と外しを続ける（下の `_winrate_floor` とヨセの予算）。基底は False＝従来どおり最善手で粘る
    TRAPS_WHEN_BEHIND = False

    # 着手後の先読みで、自ノードの解析まで済んで GPU が空いたら続けて子局面を温める応手数
    # （`ENIGMA9_PONDER_WAVE2` 本の次の順位から）。基底は 0＝従来どおり。難解＋9路だけ 3
    PONDER_EXTRA_WAVE2 = 0
    _hold_ponder = False  # True の間は `_start_ponder` を発行せず `_held_ponder` に預かる（難解＋9路の読み直しの間）
    _held_ponder = None

    def _traps_when_behind(self):
        """劣勢でも罠と外しを続ける手番か。基底はクラス属性のまま。難解＋9路は新しい機能のどれかが ON のときだけ True。"""
        return self.TRAPS_WHEN_BEHIND

    def _report_keeps_own_rare(self):
        """レポート引き下げ ON でも従来の net（own_rare つき）で外す手を選ぶ手番か。基底は False。難解＋9路の序盤だけ True。"""
        return False

    def _yose_rule(self):
        """ヨセ判定の (まだ決まっていない点とみなす所有率の絶対値, 一度ヨセになったら戻らないか)。基底は従来どおり。"""
        return PARITY9_UNSETTLED_ABS, True

    def _last_resort_rule(self):
        """レポート引き下げの最後の差し替え（`enigma_report_last_resort_pick`）の上限の組。None = 使わない（9路の難解＋だけ使う）。"""
        return None

    def _behind_cap(self, lead, cap, in_yose=False):
        """負けている手番で外す手に払ってよい損の上限を絞る。基底は cap のまま＝ビット同一。難解＋9路のレポート引き下げ ON だけが絞る。"""
        return cap

    def _winrate_floor(self, player):
        """外す手に要る着手後勝率の下限（`min_winrate`）。`TRAPS_WHEN_BEHIND` の戦略は、負けている手番（root 勝率 50% 未満）で 0。

        下限のままだと、勝率が下限を割った劣勢（19路の序盤で約 3 目）で外し候補が全部落ちて最善手だけになり、
        一致率が急に上がって不自然（ユーザーの決定 2026-12-19）。払いすぎは net 比較（E − 損）と `max_loss` が止める。
        """
        floor = float(self._setting("min_winrate"))
        if not self._traps_when_behind():
            return floor
        wr = ((self.cn.analysis or {}).get("root") or {}).get("winrate")
        if wr is None or (wr if player == "B" else 1 - wr) >= 0.5:
            return floor
        return 0.0

    def _filter_challengers(self, scored, best_gtp):
        """選択関数に渡す前の挑戦者フィルタ（返り値 (kept, dropped)）。基底は no-op＝ビット同一。

        難解＋（Enigma13PlusStrategy）だけが ΔE 床（enigma9_delta_e_filter）で上書きする。
        """
        return scored, []

    def _shortlist(self, pool):
        """子局面プローブに回す挑戦者。基底は従来の `enigma9_shortlist`（安い順 7 手）＝ビット同一。"""
        return enigma9_shortlist(pool, ENIGMA9_SHORTLIST - 1)

    def _ponder_wave2_targets(self, analysis, player):
        """先読み wave2 で温める子局面プローブの対象。基底は従来の visits 上位 8 手（pass 除く）。"""
        return enigma9_wave2_targets((analysis or {}).get("moveInfos") or [], player, ENIGMA9_SHORTLIST, 0, None)

    def _net_price(self):
        """ヨセ前の net の損失の重みの上限（min(cost_weight, これ)）。基底は 1.0＝従来どおり（ビット同一）。

        難解＋（`EnigmaPlusMixin`）だけが設定 `close_cost_weight` で上書きする。
        """
        return 1.0

    def _near_margin(self):
        """最善手が net 競争に勝った手番で、受けが易しくならない手へ替える net の許容差。基底は 0＝OFF。

        難解＋（`EnigmaPlusMixin`）だけが設定 `near_margin` で上書きする（`enigma9_near_pick`）。
        """
        return 0.0

    def _natural_loss(self, phase):
        """最善手を自然な手へ替えるときに許す損（目）。phase は opening / mid / yose。基底は 0＝OFF（ビット同一）。

        難解＋（`EnigmaPlusMixin`）だけが設定 `<phase>_natural_loss` で上書きする（`enigma9_natural_pick`）。
        """
        return 0.0

    def _natural_min_hp(self):
        """自然な手への差し替えで、替える先に要る 9段 humanPolicy の下限。"""
        return ENIGMA9_NATURAL_MIN_HP

    def _winning_natural(self):
        """勝勢の差し替え: (始めるリード, 許す損)（どちらも目）。基底は (0, 0)＝OFF（ビット同一）。

        リードがこの値以上の手番だけ、最善手が罠でも自然な手へ替える（spec §8）。難解＋だけが設定で上書きする。
        """
        return 0.0, 0.0

    def _opening_deficit_move(self, player):
        """序盤の劣勢（spec 2026-12-19-enigma-opening-deficit-design.md）で打つ手。基底は None＝OFF（ビット同一）。難解＋13/19路だけが上書きする。"""
        return None

    def _defer_opening_deficit_for_underdog(self, player):
        """序盤の劣勢を劣勢演出の罠の後へ回す手番か（第2世代 Task 3）。基底は False＝従来の順（ビット同一）。難解＋13/19路だけが上書きする。"""
        return False

    def _deficit_swap(self, best_gtp, player):
        """最善手の差し替え（同 spec §8）。結局最善手を打つ手番で呼ばれる。基底は None＝OFF（ビット同一）。難解＋13/19路だけが上書きする。"""
        return None

    def _opening_fast(self):
        """この手番を速く打つか（spec 2026-12-20-enigma-opening-fast-design.md）。基底は False＝OFF（ビット同一）。難解＋19路だけが上書きする。"""
        return False

    def _surplus_reserve(self):
        """余剰リードの罠を打つ際に残すリードの下限（目）。難解＋13路は 6.0、19路は 10.0。"""
        return ENIGMA_REPORT_SURPLUS_RESERVE

    def _effective_surplus_reserve(self, need_acc_drop=False, aim_jigo=False):
        """この手番の余剰リードの確保ライン（目）。基底は `_surplus_reserve()`。難解＋13/19路は正確度が目標に届いていない間だけ下げる。"""
        return self._surplus_reserve()

    def _target_accuracy(self):
        """終局レポート accuracy の目標値（0=OFF）。基底は 0＝ビット同一。難解＋13/19路だけが上書きする。"""
        return 0

    def _surplus_trap_max_loss(self):
        """余剰リード時に許可する自然な強い罠の最大損（目・0=OFF）。基底は 0.0＝ビット同一。難解＋13/19路だけが上書きする。"""
        return 0.0

    def _forced_hp_guard(self):
        """無条件で替えを見送る最善手 humanPolicy の上限。基底は ENIGMA9_NATURAL_FORCED_HP (0.70)。"""
        return ENIGMA9_NATURAL_FORCED_HP

    def _report_lowering_active(self):
        """レポート引き下げ機能が 1 つ以上 ON か。基底は False＝ビット同一。難解＋13/19路だけが上書きする。"""
        return False

    def _accuracy_state(self, player):
        """(need_acc_drop, live_rep)。基底は (False, None)＝ビット同一。難解＋13/19路だけが上書きする。"""
        return False, None

    def _window_extended(self, player, lead):
        """序盤の劣勢・劣勢演出の罠の窓を設定の手数の後も開け続けるか（第3世代 Task B）。基底は False＝ビット同一。"""
        return False

    def _ring_trap(self, delta_e, chosen_e=None, chosen_find=None):
        """外し・差し替えの手を盤面監視の輪で「罠」と表示するか。

        従来は E が最善手より TRAP_MIN_DELTA_E 以上大きいとき。レポート引き下げ ON は
        `enigma_report_ring_trap`（受けやすい手 find_hp >= 0.50 を除き、E >= 2.0・find_hp <= 0.25 の強い罠を足す）。
        """
        if self._report_lowering_active():
            return enigma_report_ring_trap(delta_e, chosen_e, chosen_find)
        return delta_e is not None and delta_e >= TRAP_MIN_DELTA_E

    def _try_report_fallback(
        self, entries, best_gtp, *, lead, target, in_yose, min_wr,
        surplus_trap_max_loss, forced_hp_guard, need_acc_drop, min_own_hp, player, probes,
        cap=None, aim_jigo=False,
    ):
        """`enigma_report_fallback_pick` を呼び、該当手があれば (Move, 理由) を返す。無ければ None。"""
        pick = enigma_report_fallback_pick(
            entries, best_gtp, lead=lead, target=target, in_yose=in_yose, min_wr=min_wr,
            surplus_max_loss=surplus_trap_max_loss, forced_hp_guard=forced_hp_guard,
            need_acc_drop=need_acc_drop, min_own_hp=min_own_hp, cap=cap, aim_jigo=aim_jigo,
            surplus_reserve=self._effective_surplus_reserve(need_acc_drop, aim_jigo),
            trap_keep=getattr(self, "TRAP_KEEP", None),
        )
        kind = "natural trap fallback"
        rule = self._last_resort_rule()
        if pick is None and rule is not None and not aim_jigo:
            pick = enigma_report_last_resort_pick(
                entries, best_gtp, lead=lead, rule=rule, forced_hp_guard=forced_hp_guard, in_yose=in_yose,
                min_wr=min_wr, min_own_hp=min_own_hp,
            )
            kind = "last-resort deviation"
        if pick is None:
            return None
        best_entry = next((c for c in entries if c["gtp"] == best_gtp), None)
        best_e_txt = "n/a" if best_entry is None else f"{best_entry['e']:.2f}"
        best_hp_txt = "n/a" if best_entry is None else f"{(best_entry.get('own_hp') or 0.0):.3f}"
        wr_txt = "n/a" if pick.get("wr_after") is None else f"{pick['wr_after']:.1%}"
        la_txt = "n/a" if pick.get("lead_after") is None else f"{pick['lead_after']:+.2f}"
        self._log(
            f"Report {'fallback' if kind.startswith('natural') else 'last resort'}: played {pick['gtp']} (vloss={pick['loss']:.2f}, la={la_txt}, "
            f"E={pick['e']:.2f} vs best {best_e_txt}, find_hp={pick['find']:.3f}, "
            f"own_hp={(pick.get('own_hp') or 0.0):.3f} vs best {best_hp_txt}, "
            f"wr={wr_txt}, need_acc_drop={need_acc_drop}) instead of {best_gtp}"
        )
        self._start_ponder(pick["gtp"], (probes or {}).get(pick["gtp"]), player)
        delta_e = 0.0 if best_entry is None else pick["e"] - best_entry["e"]
        self.ring_decision = {
            "kind": "natural", "phase": "report", "delta_e": delta_e,
            "trap": self._ring_trap(delta_e, pick["e"], pick["find"]),
        }
        return (
            Move.from_gtp(pick["gtp"], player=player),
            f"{self.LABEL}: {kind} {pick['gtp']} (verified loss {pick['loss']:.2f}, "
            f"expected punish {pick['e']:.2f} vs best {best_e_txt}, reply findability {pick['find']:.1%}, "
            f"9d policy {(pick.get('own_hp') or 0.0):.1%}) instead of {best_gtp}.",
        )

    def _opening_natural_move(self, move, player):
        """序盤の 9段委譲が KataGo 最善手を選んだ手番で、ほぼ同じ価値の自然な手を返す（無ければ None＝委譲の手のまま）。

        OFF・委譲の手が最善手でない・損の上限内に別の手が無い手番は追加クエリ 0 本。候補は通常解析の生の損で絞ってから
        親局面の humanSL（8 visits）で humanPolicy が下限以上の上位だけに減らし、最善手と同じ深さの子局面解析で損を検証する
        （生の損は浅い候補ほど楽観側に外れる）。罠を狙わない帯なので E は見ず、9段がいちばん打ちそうな手を選ぶ。
        最善手が 9段のほぼ必ず打つ手（`ENIGMA9_NATURAL_FORCED_HP` 以上・レポート引き下げ ON は `forced_hp_guard` 以上）なら
        替えない＝受けを省く手抜きを作らない。
        """
        limit = float(self._natural_loss("opening") or 0.0)
        cands = self.cn.candidate_moves
        if limit <= 0 or not cands or move.is_pass or cands[0]["move"] != move.gtp():
            return None
        best_gtp = cands[0]["move"]
        min_wr = float(self._setting("min_winrate"))
        min_hp = self._natural_min_hp()
        candidates, _ = parity9_build_candidates(cands, player=player, min_visits=ENIGMA9_POOL_MIN_VISITS)
        pool = enigma9_admissible(candidates, best_gtp, limit, min_wr)
        if not pool:
            self._log(f"Natural: none (opening, no other move within {limit:.2f} of {best_gtp})")
            return None
        stage_hp = self._run_query(
            "Natural opening hp",
            include_policy=True,
            ownership=False,
            visits=ENIGMA9_HP_CHILD_VISITS,
            extra_settings={"humanSLProfile": ENIGMA9_HUMAN_PROFILE, "ignorePreRootHistory": False},
        )
        if not stage_hp or "humanPolicy" not in stage_hp:
            self._log("Natural: none (opening, humanSL unavailable)")
            return None
        hp_of = enigma9_hp_lookup(stage_hp["humanPolicy"], self.game.board_size)
        best_hp = hp_of(best_gtp)
        # 歯止め: レポート引き下げ ON は forced_hp_guard（第3世代 Task A で統一）、OFF は ENIGMA9_NATURAL_FORCED_HP
        guard_hp = self._forced_hp_guard() if self._report_lowering_active() else ENIGMA9_NATURAL_FORCED_HP
        if best_hp >= guard_hp:
            self._log(f"Natural: none (opening, {best_gtp} is a near-forced 9d move, hp={best_hp:.0%})")
            return None
        natural = sorted(
            [{**c, "own_hp": hp_of(c["gtp"])} for c in pool if hp_of(c["gtp"]) >= min_hp],
            key=lambda c: (-c["own_hp"], c["loss"]),
        )[:ENIGMA9_NATURAL_OPENING_PROBES]
        if not natural:
            self._log(f"Natural: none (opening, {len(pool)} within {limit:.2f} but all under hp {min_hp:.0%})")
            return None
        probes, _ = self._probe_children([best_gtp] + [c["gtp"] for c in natural], player)
        best_lead, _ = enigma9_verified_metrics((probes.get(best_gtp) or {}).get("clean"), player)
        if best_lead is None:
            self._log("Natural: none (opening, best-move probe unavailable)")
            return None
        entries = [{"gtp": best_gtp, "loss": 0.0, "own_hp": best_hp}]
        for c in natural:
            lead_after, wr_after = enigma9_verified_metrics((probes.get(c["gtp"]) or {}).get("clean"), player)
            if lead_after is None or (wr_after is not None and wr_after < min_wr):
                continue
            entries.append({**c, "raw_loss": c["loss"], "loss": best_lead - lead_after, "wr_after": wr_after})
        pick = enigma9_natural_pick(entries, best_gtp, limit, min_hp, guard_trap=False)
        if pick is None:
            self._log(
                f"Natural: none (opening, verified losses over {limit:.2f}: "
                f"{[(c['gtp'], round(c['loss'], 2)) for c in entries[1:]]})"
            )
            return None
        wr_txt = "n/a" if pick.get("wr_after") is None else f"{pick['wr_after']:.1%}"
        self._log(
            f"Natural: played {pick['gtp']} (opening, vloss={pick['loss']:.2f}, raw {pick['raw_loss']:.2f}, "
            f"own_hp={pick['own_hp']:.3f} vs best {entries[0]['own_hp']:.3f}, wr={wr_txt}) instead of {best_gtp}"
        )
        self.ring_decision = {"kind": "natural", "phase": "opening", "trap": False}
        if not self._opening_fast():  # 序盤を速く打つ窓は補充（_opening_backfill_worker）の空き時間を潰さない
            self._start_ponder(pick["gtp"], probes.get(pick["gtp"]), player)
        return (
            Move.from_gtp(pick["gtp"], player=player),
            f"{self.LABEL}: natural opening move {pick['gtp']} (verified loss {pick['loss']:.2f}, "
            f"9d policy {pick['own_hp']:.1%}) instead of {best_gtp}.",
        )

    def _log(self, msg):
        self.game.katrain.log(f"[{type(self).__name__}] {msg}", OUTPUT_DEBUG)

    def _best_move(self, reason):
        """KataGo 最善手（無ければ policy 最上位 → pass）を返す。"""
        cands = self.cn.candidate_moves
        if cands:
            return Move.from_gtp(cands[0]["move"], player=self.cn.next_player), reason
        pol = self.cn.policy_ranking
        if pol:
            return pol[0][1], f"{reason} (policy fallback)"
        return Move(None, player=self.cn.next_player), f"{reason} (no candidates)"

    def _fast_yose_lead(self, in_yose, sign):
        """盤面監視モードのヨセで使う「通常解析 root の目差」（クエリ0本）。他は None。

        ヨセが sticky になった後の Probe の用途は外し予算の lead だけ（未確定点の
        数え直しは sticky なので不要）なので、飽和帯なら通常解析の root で足りる
        （`enigma9_yose_probe_skippable`）。監視モードに限るのは、秒読みのある実戦で
        1手 1.1 秒の追加クエリが効くのがそこだから＝それ以外の経路は従来のまま。
        """
        if not in_yose or not bool(getattr(self.game, "board_watch_active", False)):
            return None
        root_lead = (self.cn.analysis.get("root") or {}).get("scoreLead")
        return None if root_lead is None else root_lead * sign

    def _run_query(self, label, **kwargs):
        """追加クエリを1本撃って完了まで待つ。失敗時は None。"""
        analysis, error = None, False

        def on_result(a, partial_result):
            nonlocal analysis
            if not partial_result:
                analysis = a

        def on_error(a):
            nonlocal error
            error = True
            self.game.katrain.log(f"[{type(self).__name__}] {label} error: {a}", OUTPUT_ERROR)

        engine = self.game.engines[self.cn.player]
        engine.request_analysis(
            self.cn,
            callback=on_result,
            error_callback=on_error,
            priority=PRIORITY_EXTRA_AI_QUERY,
            **kwargs,
        )
        while not (error or analysis):
            self.raise_if_discarded()
            time.sleep(0.01)
            engine.check_alive(exception_if_dead=True)
        return None if error else analysis

    def _probe_children(self, gtps, player, parent_hp=False):
        """候補手ごとの子局面クエリ（クリーン解析 + humanPolicy）を全部発行してから待つ。

        返り値: ({gtp: {"clean": analysis|None, "hp": analysis|None}},
        親局面の humanSL 解析 | None)。エラーは None（その候補はスコアリングから
        外す）。1本ずつ待たずまとめて発行する（KataGo は numAnalysisThreads=12 で
        並列処理する）。`next_move` クエリの結果はノードに書き戻されない
        （コールバックだけが受け取る）ので本譜の解析を汚さず、ownership も
        要らないので強制 OFF の制約に当たらない。クリーン解析の wideRootNoise は
        通常解析と同じ既定値のまま＝応手側の候補の広がりが要る（wRN=0 だと
        非最善応手が読まれず損失テーブルが痩せる）。

        parent_hp=True で親局面（cn そのもの）の humanSL クエリ（own_hp 用）も
        同じバッチに混ぜて並列化する。humanPolicy は root NN の出力で visits に
        依存しない（子局面 hp プローブが 8visits で済んでいるのと同じ理由）ので
        ENIGMA9_HP_CHILD_VISITS で撃ち、既定 visits（config max_visits）の
        humanSL 探索の完了を逐次で待っていた壁時間をバッチに畳む
        （実測 2026-08-11・13路: 逐次 0.05〜0.27 秒 → 実質 0。spec 追記3）。
        """
        engine = self.game.engines[self.cn.player]
        child_visits = OPENING_FAST_CHILD_VISITS if self._opening_fast() else ENIGMA9_CHILD_VISITS
        results = {}
        expected = 0

        def start(key, **kwargs):
            nonlocal expected
            expected += 1

            def on_result(a, partial_result):
                if not partial_result:
                    results[key] = a

            def on_error(a):
                self.game.katrain.log(f"[{type(self).__name__}] probe {key} error: {a}", OUTPUT_ERROR)
                results[key] = None

            engine.request_analysis(
                self.cn,
                callback=on_result,
                error_callback=on_error,
                priority=PRIORITY_EXTRA_AI_QUERY,
                **kwargs,
            )

        if parent_hp:
            start(
                (None, "parent_hp"),
                include_policy=True,
                ownership=False,
                visits=ENIGMA9_HP_CHILD_VISITS,
                extra_settings={
                    "humanSLProfile": ENIGMA9_HUMAN_PROFILE,
                    "ignorePreRootHistory": False,
                },
            )
        for gtp in gtps:
            mv = Move.from_gtp(gtp, player=player)
            start(
                (gtp, "clean"),
                next_move=mv,
                include_policy=False,
                visits=child_visits,
                extra_settings={"ignorePreRootHistory": False},
            )
            start(
                (gtp, "hp"),
                next_move=mv,
                include_policy=True,
                visits=ENIGMA9_HP_CHILD_VISITS,
                extra_settings={
                    "humanSLProfile": ENIGMA9_HUMAN_PROFILE,
                    "ignorePreRootHistory": False,
                },
            )
        while len(results) < expected:
            self.raise_if_discarded()
            time.sleep(0.01)
            engine.check_alive(exception_if_dead=True)
        return (
            {gtp: {"clean": results.get((gtp, "clean")), "hp": results.get((gtp, "hp"))} for gtp in gtps},
            results.get((None, "parent_hp")) if parent_hp else None,
        )

    # ---- 着手後の先読み（相手考慮時間中の NN キャッシュ温め・判定影響ゼロ）----
    # tsumego の `_maybe_region_prefetch`（game.py）と同じ設計: **結果は使わず捨てる**。
    # 着手を返した後、人間の相手が考えている間エンジンは遊んでいるので、
    #   wave1: 選択手への相手の有力応手 top-K の局面を、相手の着手後に GUI が撃つ
    #          通常解析と同条件（visits=config・ownership=config 解決）で先に探索し、
    #   wave2: その解析が返り次第、次の自分の手番で撃つことになる子局面プローブ
    #          （clean 500v + humanSL 8v）を `_probe_children` と同条件で先回りする。
    # KataGo の NN キャッシュは局面（+ownerMap 有無）単位なので、応手が的中した
    # 手番は通常解析もプローブバッチもキャッシュヒットで数分の一に縮む。外れても
    # コストは遊んでいた GPU 時間だけ（PRIORITY_ENIGMA_PONDER=-50 は実クエリ・
    # 新規ノード解析より必ず下）。残骸の掃除は2段: 主経路は Game.play の
    # `_cancel_enigma_ponder`（相手の着手が入った瞬間＝root 解析より先に打ち切る。
    # 相手が先読みの消化前に応手すると実クエリが温めと GPU を取り合うため）、
    # 保険が次の generate_move 冒頭の `_cancel_ponder`（GUI を経ない経路用）。
    # どちらもノード単位 terminate（先読みは使い捨て複製ゲームのノードに
    # 紐づくので、本譜ノードのクエリを巻き込まない）。

    def _cancel_ponder(self):
        """前手番の先読みの残骸を打ち切る（結果はもともと捨てるだけなので副作用なし）。

        gen を進めるのが本体＝未発行のワーカー・在庫の wave2 コールバックは gen 不一致で
        自己回収する（発行済みクエリの terminate はその補助）。
        """
        game = self.game
        setattr(game, "_enigma_ponder_gen", getattr(game, "_enigma_ponder_gen", 0) + 1)
        game._enigma_ponder_owner = None
        state = getattr(game, "_enigma_ponder", None)
        if not state:
            return
        game._enigma_ponder = None
        engine, nodes = state[0], state[1]
        for node in nodes:
            engine.terminate_queries(only_for_node=node)

    def _ponder_applies(self):
        """自分が AI・次番（相手）が人間のときだけ先読みする。

        デバッグスタブ／バッチ評価は両者 human 扱いなので発火しない（バッチの
        次局面解析と GPU を取り合わない）。AI 同士の対局も発火しない（相手側の
        クエリでエンジンが遊んでいないため温めても実クエリを圧迫するだけ）。
        """
        if ENIGMA9_PONDER_REPLIES <= 0:
            return False
        players_info = getattr(self.game.katrain, "players_info", None)
        if not players_info:
            return False
        me = self.cn.next_player
        opp = "W" if me == "B" else "B"
        try:
            return (
                players_info[me].player_type == PLAYER_AI
                and players_info[opp].player_type == PLAYER_HUMAN
            )
        except (KeyError, AttributeError):
            return False

    def _start_ponder(self, gtp, probe, player, own_first=False):
        """着手 gtp を返す直前に呼ぶ。probe はその手の子局面プローブ結果（clean+hp）。

        own_first=True は子局面を読まずに決めた手番用（probe は None でよい）: 自ノードのフル解析は従来どおり
        Game.play が着手と同時に出し、先読みはそれが済んでから始める。相手の応手分布はワーカーが取る。

        重い処理（複製ゲームの再生・クエリ発行）はデーモンスレッドに逃がすので
        着手を返すのは遅れない。cn は play() で進む前にここでスナップショットする。
        gen と発行者の色は**このメインスレッドで同期的に**記録する＝相手の着手
        （Game.play の `_cancel_enigma_ponder`）が gen を進めた時点より前に必ず
        捕獲されているので、ワーカーがどれだけ遅れて発行しても gen 不一致で
        自己回収できる（実測 2026-08-11: ワーカーの sim 構築約0.1秒より速く相手が
        応手すると、状態未設定のため terminate が空振りして温めクエリが漏れ、
        次局面の実クエリが 1.6→4.4 秒に伸びた）。
        """
        if self._hold_ponder:
            self._held_ponder = (gtp, probe, player)
            return
        hp_analysis = (probe or {}).get("hp") or {}
        if not (own_first or hp_analysis.get("humanPolicy")) or not self._ponder_applies():
            return
        node = self.cn
        game = self.game
        game._enigma_ponder_own_first = own_first
        game._enigma_ponder_owner = player
        gen = getattr(game, "_enigma_ponder_gen", 0)
        threading.Thread(
            target=self._ponder_worker, args=(node, gtp, probe, player, gen, own_first), daemon=True
        ).start()

    def _ponder_human_policy(self, base, find_played, cancelled):
        """子局面を読まずに決めた手番の先読みの準備: 相手の応手分布を取り、自ノードのフル解析が済むのを待つ。

        取り消し・エラー・30 秒の時間切れは None（先読みしない）。
        """
        game, engine = self.game, self.game.engines[base.player]
        generation, deadline, got = getattr(engine, "query_generation", None), time.time() + 30.0, []
        game._enigma_ponder = (engine, [base])
        engine.request_analysis(
            base, callback=lambda a, partial_result: None if partial_result else got.append(a),
            error_callback=got.append, include_policy=True, ownership=False, visits=ENIGMA9_HP_CHILD_VISITS,
            extra_settings={"humanSLProfile": ENIGMA9_HUMAN_PROFILE, "ignorePreRootHistory": False},
            priority=PRIORITY_ENIGMA_PONDER,
        )
        while True:
            if cancelled() or time.time() > deadline or getattr(engine, "query_generation", None) != generation:
                return None
            played = find_played()
            if got and played is not None and played.analysis_complete:
                return got[0].get("humanPolicy")
            time.sleep(0.02)

    def _ponder_worker(self, node, gtp, probe, player, gen, own_first=False):
        """相手の考慮時間中の NN キャッシュ温め（結果は全部捨てる＝判定影響ゼロ）。

        選手は humanSL 順 top-`ENIGMA9_PONDER_REPLIES`（`enigma9_ponder_order`）、ジョブは
        `enigma9_ponder_jobs` の価値順を `PonderLanes` で同時 `ENIGMA9_PONDER_LANES` 本ずつ流す:
          root:  応手後局面を GUI の通常解析と同条件（visits/ownership とも config 解決）で解析。
                 `board_watch_probe_warm` が立っていれば難解のヨセ判定 Probe と同条件
                 （ownership=True・wRN=0）も1本足す（enigma spec 追記7 (2) の担当をここへ移した）
          wave2: その解析の top-`ENIGMA9_SHORTLIST` 候補の子プローブ（clean 500v + hp 8v）を
                 `_probe_children` と同条件で発行（root が未着なら着くまでレーンを持って待つ）
          own:   監視モードでは Game.play が自ノードの即時解析を fast だけにしている
                 （`_enigma_ponder_defers_own_analysis`）ので、温めが終わった後に config visits の
                 フル解析を発行する（相手が先に打てば発行されず、fast のまま）
          extra: `PONDER_EXTRA_WAVE2` > 0 なら、own が済んで GPU が空いた後に次の順位の応手の wave2 を1本ずつ流す
                 （own を遅らせない＝自ノードの解析の深さは終局レポートと正確度の追跡に効く）
        own_first=True（子局面を読まずに決めた手番）は own を待ってから、root を全部・wave2 の順に流す。
        すべて gen 不一致で自己回収（相手の着手＝`Game._cancel_enigma_ponder` が gen を進め、
        発行済みは `_enigma_ponder` のノード単位で terminate される）。
        """
        game = self.game
        engine = game.engines[player]
        defer_own = bool(getattr(game, "board_watch_active", False)) and not own_first

        def cancelled():
            return getattr(game, "_enigma_ponder_gen", 0) != gen

        def find_played():
            # Game.play が作る本譜の自ノード（ワーカーはスレッドなので、着手が本譜に乗った後に探す）
            return next(
                (c for c in node.children if c.move and c.move.player == player and c.move.gtp() == gtp),
                None,
            )

        def issue_own_now():
            # 監視モードでは Game.play が自ノードの即時解析を fast だけにしている
            # （`_enigma_ponder_defers_own_analysis`）。温めを1本も出せない手番でフル解析を誰も
            # 出さないと自ノードが fast のまま取り残されるので、その場で出して従来の挙動に戻す
            # （相手が既に着手した gen 不一致の経路では出さない＝fast のままでよい）
            if not defer_own:
                return
            played = find_played()
            if played is not None:
                played.analyze(engine, priority=PRIORITY_ENIGMA_PONDER)

        try:
            opponent = "W" if player == "B" else "B"
            human_policy = ((probe or {}).get("hp") or {}).get("humanPolicy")
            if not human_policy and not own_first:
                issue_own_now()
                return
            sim = tsumego_simulation_game(game, node)
            if sim is None:
                issue_own_now()
                return
            sim.play(Move.from_gtp(gtp, player=player), ignore_ko=True)
            base = sim.current_node
            if own_first:
                human_policy = self._ponder_human_policy(base, find_played, cancelled)
                if not human_policy:
                    return
            order = enigma9_ponder_order(human_policy, game.board_size)
            children, picks = {}, []
            for reply in order:
                if len(picks) >= ENIGMA9_PONDER_REPLIES:
                    break
                if getattr(game, "_enigma_ponder_gen", 0) != gen:
                    return  # 相手が既に着手した（発行前に気づけた分は発行しない）
                sim.set_current_node(base)
                try:
                    children[reply] = sim.play(Move.from_gtp(reply, player=opponent), ignore_ko=True)
                except IllegalMoveException:
                    continue
                picks.append(reply)
            if not picks:
                issue_own_now()
                return
            probe_warm = bool(getattr(game, "board_watch_probe_warm", False))
            nodes = [children[g] for g in picks]  # own ジョブが本譜ノードを後から足す（terminate 対象）
            game._enigma_ponder = (engine, nodes)
            self._log(f"Ponder: warming replies {picks} to {gtp}")
            if getattr(game, "_enigma_ponder_gen", 0) != gen:
                game._enigma_ponder = None  # 発行前に相手が着手した＝何も出さない
                return

            state_lock = threading.Lock()
            root_results, waiting = {}, {}

            def discard(*_args, **_kwargs):
                return None

            report_warm = self._report_lowering_active()

            def issue_wave2_report(reply, done):
                # 束 ON（第2世代 Task 4）: 次の手番の `_generate_move` は最初に親 humanSL（8v）を撃ち、その humanPolicy で
                # 通常解析に居ない 9段候補を注入して子局面を読む。親 humanSL を同条件で先に温め、返った humanPolicy で
                # 注入候補も wave2 に足す。done() はどの経路（取り消し・エラー・humanPolicy 欠損・対象なし・全完了）でも
                # ちょうど 1 回だけ呼ぶ＝PonderLanes のレーンを漏らさない（漏れると後ろの own ジョブが飢える）
                analysis = root_results.get(reply)
                base_targets = list(self._ponder_wave2_targets(analysis, player) or [])
                if cancelled():
                    done()
                    return
                child = children[reply]
                infos = sorted((analysis or {}).get("moveInfos") or [], key=lambda d: d.get("order", 10**6))
                best_next = infos[0].get("move") if infos else None
                finished, hp_done = [False], [False]

                def finish():
                    with state_lock:
                        if finished[0]:
                            return
                        finished[0] = True
                    done()

                def on_parent_hp(result=None, partial_result=False):
                    if partial_result:
                        return
                    with state_lock:
                        if hp_done[0]:
                            return
                        hp_done[0] = True
                    if cancelled():
                        finish()
                        return
                    targets = list(base_targets)
                    human = result.get("humanPolicy") if isinstance(result, dict) else None
                    if human:
                        child_hp_of = enigma9_hp_lookup(human, game.board_size)
                        injected = enigma_inject_human_candidates(
                            targets, best_next, child_hp_of, game.board_size, top_k=ENIGMA_REPORT_INJECT_TOP_K,
                        )
                        targets += [c["gtp"] for c in injected]
                    if not targets:
                        finish()
                        return
                    pending = [2 * len(targets)]

                    def one_done(_analysis=None, partial_result=False):
                        if partial_result:
                            return
                        with state_lock:
                            pending[0] -= 1
                            last = pending[0] == 0
                        if last:
                            finish()

                    for g2 in targets:
                        mv2 = Move.from_gtp(g2, player=player)
                        engine.request_analysis(
                            child, next_move=mv2, callback=one_done, error_callback=one_done,
                            include_policy=False, visits=ENIGMA9_CHILD_VISITS,
                            extra_settings={"ignorePreRootHistory": False},
                            priority=PRIORITY_ENIGMA_PONDER,
                        )
                        engine.request_analysis(
                            child, next_move=mv2, callback=one_done, error_callback=one_done,
                            include_policy=True, visits=ENIGMA9_HP_CHILD_VISITS,
                            extra_settings={
                                "humanSLProfile": ENIGMA9_HUMAN_PROFILE,
                                "ignorePreRootHistory": False,
                            },
                            priority=PRIORITY_ENIGMA_PONDER,
                        )

                # `_probe_children(parent_hp=True)` と同条件（ownership は明示で False＝ownerMap の有無はキャッシュキー）
                engine.request_analysis(
                    child, callback=on_parent_hp, error_callback=on_parent_hp,
                    include_policy=True, ownership=False, visits=ENIGMA9_HP_CHILD_VISITS,
                    extra_settings={"humanSLProfile": ENIGMA9_HUMAN_PROFILE, "ignorePreRootHistory": False},
                    priority=PRIORITY_ENIGMA_PONDER,
                )

            def issue_wave2(reply, done):
                if report_warm:
                    issue_wave2_report(reply, done)
                    return
                analysis = root_results.get(reply)
                targets = self._ponder_wave2_targets(analysis, player)
                if not targets or cancelled():
                    done()
                    return
                child = children[reply]
                pending = [2 * len(targets)]

                def one_done(_analysis=None, partial_result=False):
                    if partial_result:
                        return
                    with state_lock:
                        pending[0] -= 1
                        last = pending[0] == 0
                    if last:
                        done()

                for g2 in targets:
                    mv2 = Move.from_gtp(g2, player=player)
                    engine.request_analysis(
                        child, next_move=mv2, callback=one_done, error_callback=one_done,
                        include_policy=False, visits=ENIGMA9_CHILD_VISITS,
                        extra_settings={"ignorePreRootHistory": False},
                        priority=PRIORITY_ENIGMA_PONDER,
                    )
                    engine.request_analysis(
                        child, next_move=mv2, callback=one_done, error_callback=one_done,
                        include_policy=True, visits=ENIGMA9_HP_CHILD_VISITS,
                        extra_settings={
                            "humanSLProfile": ENIGMA9_HUMAN_PROFILE,
                            "ignorePreRootHistory": False,
                        },
                        priority=PRIORITY_ENIGMA_PONDER,
                    )

            def start(job, done):
                kind, reply = job
                if kind == "root":
                    child = children[reply]

                    def on_root_end(analysis):
                        with state_lock:
                            root_results[reply] = analysis
                            w = waiting.pop(reply, None)
                        done()
                        if w is not None:
                            issue_wave2(reply, w)

                    def on_root(analysis, partial_result):
                        if not partial_result:
                            on_root_end(analysis)

                    # visits / ownership は渡さない＝GUI の通常解析と同じ config 解決に
                    # なり、実クエリと同一条件で温まる（ownerMap 有無はキャッシュキー）
                    engine.request_analysis(
                        child, callback=on_root, error_callback=lambda a: on_root_end(None),
                        priority=PRIORITY_ENIGMA_PONDER,
                    )
                    if probe_warm:
                        engine.request_analysis(
                            child, callback=discard, error_callback=discard,
                            include_policy=False, ownership=True,
                            extra_settings={"ignorePreRootHistory": False, "wideRootNoise": 0.0},
                            priority=PRIORITY_ENIGMA_PONDER,
                        )
                elif kind == "wave2":
                    with state_lock:
                        ready = reply in root_results
                        if not ready:
                            waiting[reply] = done
                    if ready:
                        issue_wave2(reply, done)
                else:  # own: 本譜の自ノード（Game.play が作る）のフル解析を温めの後に
                    played = find_played()
                    if played is not None:
                        nodes.append(played)
                        if extras:
                            played.analyze(engine, priority=PRIORITY_ENIGMA_PONDER, on_complete=run_extras)
                        else:
                            played.analyze(engine, priority=PRIORITY_ENIGMA_PONDER)
                    done()

            wave2 = [("wave2", r) for r in picks[: ENIGMA9_PONDER_WAVE2 + self.PONDER_EXTRA_WAVE2]]
            extras = wave2[ENIGMA9_PONDER_WAVE2:]

            def run_extras():
                PonderLanes(extras, 1, start, cancelled).run()

            if own_first:
                PonderLanes([("root", r) for r in picks] + wave2, ENIGMA9_PONDER_LANES, start, cancelled).run()
                return
            jobs = enigma9_ponder_jobs(picks, ENIGMA9_PONDER_WAVE2)
            if defer_own:
                jobs.append(("own", gtp))
            else:
                jobs += extras  # 監視モード以外は自ノードのフル解析を Game.play が着手と同時に出している
            PonderLanes(jobs, ENIGMA9_PONDER_LANES, start, cancelled).run()
        except Exception as e:
            self.game.katrain.log(
                f"[{type(self).__name__}] ponder error: {e!r}", OUTPUT_DEBUG
            )

    def _terminal_band_move(self, cands, player):
        """終局帯（ゲート1b）の処理。該当すれば (Move, 理由)、しなければ None（通常の選択へ進む）。

        `_generate_move` から機械的に抽出した（挙動不変）。擬態（13路）`Mimic13Strategy` と共有する。
        """
        # ---- ゲート1b: 終局帯（pass が margin 未満の損失で候補に居る＝盤上に margin 以上の
        # 手が無い）では難解さの選択をしない ----
        # area scoring では終局後も自陣埋めが 0 目損で候補に並び、KataGo の最善手が pass に
        # ならないまま「最も難解な 0 目損の埋め手」を選び続けていた（実測 game_20260828_064054
        # move 57: pass 3位・損失 0.07、0目損の候補25手 → H1 へ外し）。終局処理は 9d に倣う:
        # (1) 相手が直前にパス → パス（クエリ0本）、(2) 9d の最上位が pass → パス、
        # (3) 9d の最上位の盤上の手が KataGo 候補で margin 未満の損 → その手（ダメ・取り込み・
        # ツギ）、(4) それ以外は最善手。humanSL はプローブバッチの親 humanSL と同一条件の
        # 8visits（子プローブ無し）。pass の損失が margin 以上の手番はビット同一
        pass_loss = enigma9_pass_loss(cands)
        if self.cn.move is not None and self.cn.move.is_pass:
            # 相手がパス → 難解さで惑わす相手はもう居ない。(a) pass の損失 < margin → パス
            # （クエリ0本）。(b) そうでなければ ownership を1本撃ち、全点が決着
            # （`enigma9_board_settled`）ならパス＝pass が大損に出るのは chinese ルールが
            # 未取り込みの死石を生きと数えるためで、終局すれば ownership どおりに数えられる
            # （実測 game_20260828_065952 @82+4: pass 126 目損なのに全81点 |o| >= 0.97。旧実装は
            # 白がパスし続ける中で死石を 25 手かけて1子ずつ取り込んだ）。(c) 未決着点が
            # あれば最善手（ダメ・本当の未決着＝KataGo に任せる。外しはしない）
            if pass_loss is not None and pass_loss < _AREA_PASS_MARGIN:
                self._log(
                    f"Terminal: opponent passed, pass loses {pass_loss:.2f} < {_AREA_PASS_MARGIN} -> pass"
                )
                return (
                    Move(None, player=player),
                    f"{self.LABEL}: opponent passed and passing loses only {pass_loss:.2f}, passing.",
                )
            probe = self._run_query(
                "Probe",
                include_policy=False,
                ownership=True,
                extra_settings={"ignorePreRootHistory": False, "wideRootNoise": 0.0},
            )
            ownership = (probe or {}).get("ownership")
            n_unsettled = (
                None if ownership is None else sum(1 for o in ownership if abs(o) < ENIGMA9_SETTLED_ABS)
            )
            loss_txt = "n/a" if pass_loss is None else f"{pass_loss:.2f}"
            if enigma9_board_settled(ownership):
                self._log(
                    f"Terminal: opponent passed, pass loses {loss_txt} but every point is settled "
                    f"(|own| >= {ENIGMA9_SETTLED_ABS}) -> pass"
                )
                return (
                    Move(None, player=player),
                    f"{self.LABEL}: opponent passed and the board is fully settled, passing.",
                )
            self._log(
                f"Terminal: opponent passed, pass loses {loss_txt}, unsettled={n_unsettled} -> best move (no deviation)"
            )
            return self._best_move(f"{self.LABEL}: opponent passed but the board is not settled, playing best move.")
        if pass_loss is not None and pass_loss < _AREA_PASS_MARGIN:
            _, stage_hp = self._probe_children([], player, parent_hp=True)
            human_top = enigma9_human_top((stage_hp or {}).get("humanPolicy"), self.game.board_size)
            if human_top is None:
                self._log(f"Terminal: pass loses {pass_loss:.2f} but humanSL unavailable -> best move")
                return self._best_move(f"{self.LABEL}: game is nearly over, humanSL unavailable, playing best move.")
            top_gtp, top_hp, pass_hp = human_top
            if enigma9_terminal_pass(pass_loss, pass_hp, top_hp):
                self._log(
                    f"Terminal: pass loses {pass_loss:.2f}, humanSL pass {pass_hp:.1%} >= {top_gtp} {top_hp:.1%} -> pass"
                )
                return (
                    Move(None, player=player),
                    f"{self.LABEL}: game is over (pass loses {pass_loss:.2f}, a 9d would pass), passing.",
                )
            finish_loss = enigma9_terminal_move(top_gtp, cands)
            if self._report_lowering_active() and (finish_loss is None or top_gtp == cands[0]["move"]):
                root_lead = (self.cn.analysis.get("root") or {}).get("scoreLead")
                term_lead = None if root_lead is None else root_lead * (1 if player == "B" else -1)
                tswap = enigma_terminal_swap(
                    cands, player, stage_hp["humanPolicy"], self.game.board_size, term_lead,
                    forced_hp_guard=self._forced_hp_guard(),
                )
                if tswap is not None:
                    sw_gtp, sw_loss, sw_hp = tswap
                    self._log(
                        f"Terminal swap: played {sw_gtp} (loss {sw_loss:.2f}, own_hp={sw_hp:.1%}, "
                        f"lead={'n/a' if term_lead is None else f'{term_lead:+.1f}'}) instead of {cands[0]['move']}"
                    )
                    return (
                        Move.from_gtp(sw_gtp, player=player),
                        f"{self.LABEL}: terminal natural swap {sw_gtp} (loss {sw_loss:.2f}, 9d policy {sw_hp:.1%}) "
                        f"instead of {cands[0]['move']}.",
                    )
            if finish_loss is not None:
                self._log(
                    f"Terminal: pass loses {pass_loss:.2f}, humanSL prefers {top_gtp} {top_hp:.1%} over pass "
                    f"{pass_hp:.1%} -> play it (loss {finish_loss:.2f}), no deviation"
                )
                return (
                    Move.from_gtp(top_gtp, player=player),
                    f"{self.LABEL}: game is nearly over, playing the 9d finishing move {top_gtp} "
                    f"(loss {finish_loss:.2f}) instead of a deviation.",
                )
            self._log(
                f"Terminal: pass loses {pass_loss:.2f}, humanSL top {top_gtp} {top_hp:.1%} is not a cheap "
                f"KataGo candidate -> best move"
            )
            return self._best_move(f"{self.LABEL}: game is nearly over, playing best move (no deviation).")
        return None

    def generate_move(self) -> Tuple[Move, str]:
        # per-move 時間の常時ログ（tsumego と同形式）。体感時間はこれに
        # 直前の通常解析（GUI 側の待ち）が乗る
        started = time.time()
        try:
            return self._generate_move()
        finally:
            self.game.katrain.log(
                f"[{type(self).__name__}] 着手決定に {time.time() - started:.1f} 秒", OUTPUT_INFO
            )

    def _generate_move(self) -> Tuple[Move, str]:
        self._cancel_ponder()  # 前手番の先読みの残骸を最初に打ち切る
        self._turn_parent_hp = None
        # 選び直し（9路の読み直し `_confirmed_generate_move`）では同じ手番の子局面を引き継ぐ。それ以外は常に空から
        self._turn_probe_cache = dict(getattr(self, "_turn_probe_seed", None) or {})
        self._deficit_entries = []
        self._acc_state_cache = None  # `_accuracy_state` の手番ごとの集計（第3世代 Task B）
        # 盤面監視の輪に「罠」と出すための記録（board-watch spec 追記15）。着手ノードの `ai_decision` に写る
        # （`generate_ai_move`）。記録だけで、解析条件・採用判断には一切使わない。自己対局ハーネスが読む
        # `last_decision_info`（一致率ひかえめの判定情報）とは別の属性＝ハーネスの集計を変えない
        self.ring_decision = {"kind": "best", "trap": False}
        self.wait_for_analysis()
        player = self.cn.next_player
        sign = 1 if player == "B" else -1
        opponent = "W" if player == "B" else "B"

        # ---- ゲート1: 対応盤サイズ専用（9路版=9 / 13路版=13） ----
        side = self.BOARD_LEN
        if max(self.game.board_size) != side:
            self.game.katrain.log(
                f"[{type(self).__name__}] board size {self.game.board_size} is not {side}x{side}; "
                f"this mode is {side}x{side}-only, playing KataGo best move",
                OUTPUT_INFO,
            )
            return self._best_move(f"{self.LABEL}: not a {side}x{side} board, playing best move.")

        # ---- ゲート1の次: 序盤の劣勢（難解＋13/19路 `opening_deficit_until_move`・既定 0=OFF・spec 2026-12-19-enigma-opening-deficit-design.md）----
        # 9段委譲より前＝委譲の窓の中でも 4 手目から働く。打つ手が無ければ従来の流れ（委譲・罠・net 比較）へ落ちる。
        # レポート引き下げ ON で劣勢演出の罠の窓が開いている手番は、罠を先に探して、打てなかったときだけ後で呼ぶ
        # （`_defer_opening_deficit_for_underdog`・第2世代 Task 3。先に呼ぶと 19路 885 手番で劣勢演出の罠が 1 回しか打たれなかった）
        deferred_deficit = self._defer_opening_deficit_for_underdog(player)
        if deferred_deficit:
            self._log(f"Deficit: deferred to the underdog trap (move {self.cn.depth})")
        else:
            deficit = self._opening_deficit_move(player)
            if deficit is not None:
                return deficit

        # ---- ゲート1a: 序盤の HumanStyle 9段委譲（`<prefix>_opening_humanstyle_moves`・0=OFF） ----
        # 対局の手数がスライダー値未満の手番は難解さの選択に入らず、素の 9 段（rank_9d・
        # modern_style）として打つ＝jigo のヨセ委譲 `jigo_endgame_humanstyle` の鏡像。序盤は
        # E≈0 の帯で own_rare（自手の珍しさ）だけが順位を決め、hp<0.025 の点へ外しても相手の
        # 実損失は 0.17 目（実測 2026-09-03・13路 29 局）＝騙せていないのに「珍しい手」だけが
        # 残るので、13/19 路は既定 20 手まで丸ごと 9 段に任せる（9路は既定 OFF）。
        # この手番では先読み（ponder）を起動しない＝残骸は冒頭の `_cancel_ponder` が従来どおり
        # 掃除する。手数以上の手番は解析条件・採用判断ともビット同一
        opening_moves = self._setting("opening_humanstyle_moves")
        if enigma9_opening_handoff(self.cn.depth, opening_moves):
            self._log(f"Opening handoff: move={self.cn.depth} < thr={int(opening_moves)} -> HumanStyle rank_9d")
            delegate = HumanStyleStrategy(self.game, {"human_kyu_rank": -8, "modern_style": True})
            if self._opening_fast():
                delegate.stage_visits = (OPENING_FAST_HP_VISITS, OPENING_FAST_CLEAN_VISITS)
            move, thoughts = delegate.generate_move()
            # 難解＋の自然な手への差し替え（`opening_natural_loss`・既定 OFF）。委譲の手が最善手のときだけ
            natural = self._opening_natural_move(move, player)
            if natural is not None:
                return natural
            return move, f"[{self.LABEL}→9d opening] {thoughts}"

        cands = self.cn.candidate_moves
        if not cands:
            return self._best_move(f"{self.LABEL}: no candidate moves.")
        best_gtp = cands[0]["move"]
        if best_gtp == "pass":
            # パスが最善＝終局処理。ダメ詰め・終局判定はエンジンに委ねる
            return self._best_move(f"{self.LABEL}: best move is pass, playing it.")

        # ---- ゲート1b: 終局帯（`_terminal_band_move`・擬態13路と共有）----
        terminal = self._terminal_band_move(cands, player)
        if terminal is not None:
            return terminal

        max_loss = float(self._setting("max_loss"))
        large_cap = float(self._setting("large_lead_max_loss"))
        min_wr = self._winrate_floor(player)
        margin = float(self._setting("net_margin"))
        endgame_move = int(self._setting("endgame_move"))
        unsettled_max = int(self._setting("unsettled_max"))
        target = float(self._setting("target_score"))
        aim_jigo = bool(self._setting("aim_jigo"))
        if aim_jigo:
            # 持碁〜2目以内の負け（優先度 持碁 > 2目以内の負け > それ超の負け）を
            # 狙うオプション。狙い点は許容帯 [-2, 0] の中心 ENIGMA9_JIGO_TARGET
            # （定数の docコメント参照）。target_score は無視する。
            # 勝率フロアは無効化する＝意図して勝率 50% を割りに行くモードなので
            # 勝率では安全を測れない（ヨセで lead が僅かに負＝設計どおりの局面ほど
            # 探索値の勝率が急落し、正当な外しを全部ブロックする）。安全は
            # 「検証済み損失 <= cap <= lead - target」＝着手後も target を割らない、
            # が引き受ける（中盤は enigma9_aim_cap、ヨセは既存の余剰予算がそのまま）。
            # 勝勢時の削りは既存の消費モードを target=-1 で流用＝1手の損失は
            # large_lead_max_loss で頭打ち・選択は難解さ net 最大なので、
            # 「大差でもバレる大損失手は打たない」は通常の難解モードと同じ機構が担保
            target = ENIGMA9_JIGO_TARGET
            min_wr = 0.0

        # ---- ゲート2: ヨセ判定と外し予算（parity9 と同じ 手数 AND 未確定点・sticky）----
        # ヨセ前は Probe を撃たない（parity9_is_endgame は depth < endgame_move で
        # 常に False なので ownership が要らない）＝序盤〜中盤はクエリ1本節約
        endgame_flag = f"_{self.KEY_PREFIX}_endgame"
        yose_abs, yose_sticky = self._yose_rule()
        in_yose = yose_sticky and bool(getattr(self.game, endgame_flag, False))
        cap = max_loss
        # 盤面監視モードのヨセ（sticky 後）は、cap が飽和していれば Probe を省く
        # （`enigma9_yose_probe_skippable`）。省いた手番の cap は max_loss で従来と同値、
        # 接戦（余剰が薄く lead がそのまま予算になる帯）では従来どおり撃つ
        self.game.board_watch_probe_warm = False
        yose_lead = None  # ヨセの手番のリード（勝勢の差し替え `_winning_natural` が見る。ヨセ前は lead_now）
        if in_yose or self.cn.depth >= endgame_move:
            fast_lead = self._fast_yose_lead(in_yose, sign)
            if enigma9_yose_probe_skippable(fast_lead, target, max_loss):
                cap = max_loss
                yose_lead = fast_lead
                self._log(
                    f"Endgame budget: lead~{fast_lead:.2f} target={target:.1f} "
                    f"cap={cap:.2f} (watch: probe skipped)"
                )
            else:
                # 次の手番もこの Probe を撃つ見込み＝盤面監視モードの応手先読みに
                # 同条件（ownership 付き・wRN=0）の温めを1本足させる
                self.game.board_watch_probe_warm = True
                # ownership=True を明示するのはユーザーのローカル設定が
                # _enable_ownership=false でも未確定度を測れるようにするため。
                # wideRootNoise=0 は root の scoreLead の精度用（この moveInfos を
                # 候補の損失判定に使ってはいけない＝プールは通常解析から作る）
                probe = self._run_query(
                    "Probe",
                    include_policy=False,
                    ownership=True,
                    extra_settings={"ignorePreRootHistory": False, "wideRootNoise": 0.0},
                )
                ownership = probe.get("ownership") if probe else None
                n_unsettled = (
                    None if ownership is None
                    else sum(1 for o in ownership if abs(o) < yose_abs)
                )
                if not in_yose and parity9_is_endgame(
                    self.cn.depth, ownership, endgame_move, unsettled_max, yose_abs
                ):
                    if yose_sticky:
                        setattr(self.game, endgame_flag, True)
                    in_yose = True
                self._log(
                    f"Endgame check: depth={self.cn.depth} thr={endgame_move} "
                    f"unsettled={n_unsettled} max={unsettled_max} -> {'yose' if in_yose else 'not yet'}"
                )
                if in_yose:
                    root_lead = (probe or {}).get("rootInfo", {}).get("scoreLead")
                    if root_lead is None:
                        self._log("Endgame: lead unavailable -> best move")
                        return self._best_move(f"{self.LABEL}: endgame, lead unavailable, playing best move.")
                    lead = root_lead * sign
                    yose_lead = lead
                    budget = lead - target
                    cap = min(max_loss, budget)
                    if self._traps_when_behind() and lead < 0 and not aim_jigo:
                        # 負けているヨセは守る目差が無い＝最善手だけにせず、net で見合う罠を探し続ける
                        cap = self._behind_cap(lead, max_loss, in_yose=True)
                    self._log(
                        f"Endgame budget: lead={lead:.2f} target={target:.1f} cap={cap:.2f}"
                    )
                    if cap <= ENIGMA9_MIN_BUDGET:
                        return self._best_move(
                            f"{self.LABEL}: endgame, securing result (lead {lead:.2f} vs "
                            f"target {target:.1f}), playing best move."
                        )

        # ---- ゲート2b: 勝勢時の消費モード（ヨセ前のみ）----
        # 通常 cap いっぱい外しても目標差まで縮まらない勝勢では、余剰リード
        # budget = lead − target を予算に cap を enigma9_large_lead_max_loss まで
        # 緩和し、net の損失項を cost_weight = max_loss / budget に割り引く
        # （cap を広げるだけでは E が損失に見合わず帯が使われない。詳細は
        # enigma9_spending_plan の docstring）。lead は通常解析 root の scoreLead
        # （クエリ0本。budget の閾値判定に wRN=0.04 の root ノイズは十分小さい）
        cost_weight = 1.0
        lead_now = None
        if not in_yose:
            root_info = self.cn.analysis.get("root") or {}
            root_lead = root_info.get("scoreLead")
            lead_now = None if root_lead is None else root_lead * sign
            cap, cost_weight, sp_budget = enigma9_spending_plan(
                lead_now, target, max_loss, large_cap
            )
            cap = self._behind_cap(lead_now, cap)
            if cost_weight < 1.0:
                self._log(
                    f"Spend: lead={lead_now:.2f} budget={sp_budget:.2f} cap={cap:.2f} "
                    f"cost_weight={cost_weight:.2f}"
                )
            if aim_jigo:
                # 中盤も cap を余剰 budget = lead - target で頭打ちにする（ヨセ予算の
                # 中盤版）。lead <= target（持碁狙いを下回っている）なら最善手で
                # 維持/挽回＝「2目超の負け」への滑落をここで止める。lead が取れない
                # 手番は狙いようがないのでフェイルセーフ（最善手）
                cap = enigma9_aim_cap(lead_now, target, cap)
                if cap is None:
                    self._log("AimJigo: lead unavailable -> best move")
                    return self._best_move(
                        f"{self.LABEL}: aim-jigo, lead unavailable, playing best move."
                    )
                if cap <= ENIGMA9_MIN_BUDGET:
                    self._log(
                        f"AimJigo: lead {lead_now:.2f} <= target {target:.1f} -> best move"
                    )
                    return self._best_move(
                        f"{self.LABEL}: aim-jigo, holding at target (lead {lead_now:.2f} vs "
                        f"{target:.1f}), playing best move."
                    )

        # ---- 接戦の損の重み（難解＋ `close_cost_weight`・既定 1.0＝OFF・ヨセ前のみ）----
        # net の損失項の重みを min(cost_weight, price) に下げる＝損を軽く数えて、接戦でも罠に払いやすくする
        # （spec 2026-12-17-enigma-best-reduction-design.md。13路の反実仮想 2026-11-16 で price 0.5 は接戦の
        # 外し 3.0→4.7 回/局・相手の損 +2.0 目・自分の損 +3.1 目）。min なので勝勢の消費モードでも重みが price を
        # 超える手番（リードが少しだけ多い帯）は下がる＝リードが増えると重みが上がる逆転を作らない。
        # cost_weight 自体は賭け罠・捨て身の罠の窓の判定（接戦／消費モードの区別）に使うので変えない。
        # ヨセは target を守る局面なので従来どおり。基底（難解）は price 1.0＝ビット同一
        net_cost_weight = cost_weight
        price = float(self._net_price())
        if not in_yose and price < cost_weight:
            net_cost_weight = price
            self._log(f"Close price: cost_weight {cost_weight:.2f} -> {net_cost_weight:.2f}")

        # ---- 序盤の賭け罠（gamble）の窓（spec 2026-09-17-enigma-gamble-design.md）----
        # ヨセ前 × 消費モードでない（余剰リードが max_loss 以下＝互角〜小差）× 手数が窓の中。
        # until_move 0（既定）= OFF＝以降の分岐はすべて従来どおり（ビット同一）。cap は動かさない
        gamble_until = int(self._setting("gamble_until_move") or 0)
        gamble_on = (
            not in_yose and cost_weight >= 1.0 and enigma9_gamble_window(self.cn.depth, gamble_until)
        )

        # ---- 捨て身の罠（overdraft）の窓（spec 2026-09-18-enigma-overdraft-design.md）----
        # ヨセ前 × 勝勢の消費モード（cost_weight < 1）× deficit > 0。OFF（既定）なら None＝以降の分岐は
        # すべて従来どおり（ビット同一）。賭け罠（cost_weight >= 1 の手番）とは排他。lead_now は
        # `not in_yose` の分岐でしか定義されないので、その内側でだけ参照する
        over_win = None
        over_upper = min(target, float(self._setting("overdraft_answered_max")))  # 資格の帯の上端（exclusive）
        if not in_yose and cost_weight < 1.0:
            over_win = enigma9_overdraft_window(
                self._setting("overdraft_deficit"), in_yose, cost_weight, lead_now, cap, large_cap,
                upper=over_upper,
            )

        # ---- 劣勢演出の罠（underdog）の窓（spec 2026-11-17-enigma-underdog-design.md）----
        # 手数の窓 × ヨセ前。until_move 0（既定）なら何も触らない＝以降の分岐はすべて従来どおり（ビット同一）。
        # 手数の窓の中は捨て身の罠を置き換える（帯・下限・天井・プローブ数はこのオプションの値。リードして
        # いない・天井まで払っても帯に届かない手番は over_win も None＝通常の選択と賭け罠だけ）。
        # 消費モードかどうかは問わない。lead_now は `not in_yose` の分岐でしか定義されない
        under_on = False
        under_until = int(self._setting("underdog_until_move") or 0)
        if not in_yose and 0 < under_until <= self.cn.depth and self._window_extended(player, lead_now):
            # 延長区間（第3世代 Task B・spec 2026-12-21-enigma-plus-v3-competitive-lowering-design.md §4.1(a)）:
            # 正確度が目標に届いていないかリードが目標差を超えている間は、ヨセ前まで窓を開け続ける
            self._log(f"Underdog: window extended past move {under_until} (lead {lead_now:.2f})")
            under_until = self.cn.depth + 1
        if not in_yose and enigma9_gamble_window(self.cn.depth, under_until):
            under_deficit = float(self._setting("underdog_deficit"))
            over_upper = min(target, ENIGMA9_UNDERDOG_UPPER)
            over_win = enigma9_underdog_window(
                self.cn.depth, under_until, under_deficit, in_yose, lead_now, cap, large_cap, over_upper
            )
            under_on = over_win is not None

        # ヨセでは「自手の意外さ」を net から外す（`enigma9_own_rarity_weight`）
        w_own = enigma9_own_rarity_weight(in_yose)

        # ---- 局所性オプション（13/19路・9路にも既定 OFF で露出）----
        # own_rare を「相手の直前手／KataGo 最善手」の近傍で減衰させ、net の同点帯では最も
        # 近い手を採る。σ<=0 なら prox は全候補 1.0・選択は従来 choose＝ビット同一
        loc_stddev = float(self._setting("locality_stddev") or 0.0)
        loc_slack = float(self._setting("locality_slack") or 0.0)
        last_coords = self.cn.move.coords if (self.cn.move and not self.cn.move.is_pass) else None
        anchors = enigma9_anchors(last_coords, best_gtp) if loc_stddev > 0 else []

        # ---- 自然さの床（9/13/19路・既定 OFF）----
        # 外す先（最善手以外）に要る 9段 humanPolicy の下限。own_rare は「humanPolicy が低いほど加点」で
        # 人間らしさの下限を持たないため、9段がほぼ打たない手（hp 0.1% 等）へも外していた。通常の外し・賭け罠・
        # 捨て身の罠・劣勢演出の罠のすべてに効き、最善手は落とさない。0 = OFF＝ビット同一。判定は候補を選んだ後・
        # 子局面を読む前（spec 2026-12-20-enigma-floor-first-design.md）
        min_own_hp = float(self._setting("min_own_hp") or 0.0)
        report_active = self._report_lowering_active()
        keep_own_rare = report_active and self._report_keeps_own_rare()  # 9路の序盤の研究外し（13/19路は常に False）
        target_acc = self._target_accuracy() if report_active else 0
        surplus_trap_max_loss = self._surplus_trap_max_loss() if report_active else 0.0
        forced_hp_guard = self._forced_hp_guard() if report_active else ENIGMA9_NATURAL_FORCED_HP
        # 正確度の追跡（第3世代 Task B で `_accuracy_state` に切り出し、序盤の劣勢・劣勢演出の罠の延長と同じ値を使う）
        need_acc_drop, live_rep = self._accuracy_state(player)
        if report_active:
            if live_rep is not None:
                self._log(
                    f"Report: moves={live_rep['moves']} top1={live_rep['top1_rate']:.1%} "
                    f"acc={live_rep['accuracy']:.1f} (target={target_acc or 'OFF'}) "
                    f"wt_loss={live_rep['wt_loss']:.2f} need_acc_drop={need_acc_drop}"
                )
            else:
                self._log(
                    f"Report: moves=0 (target={target_acc or 'OFF'}) need_acc_drop={need_acc_drop}"
                )
        lead_here = yose_lead if in_yose else lead_now
        # 余剰リードの罠に払ってよい上限（`enigma_surplus_cap`＝差し替えの出口と同じ値）。通常上限 cap より広い手番は、
        # その帯の手を追加で検証して出口の在庫にだけ足す（下の `enigma_surplus_probe_picks`）。確保ラインは出口
        # （`_try_report_fallback`）と同じ実効値（正確度が目標に届いていない間は低い値・第3世代 Task A）
        surplus_cap = 0.0
        surplus_reserve = self._surplus_reserve()
        if report_active:
            surplus_reserve = self._effective_surplus_reserve(need_acc_drop, aim_jigo)
            surplus_cap = enigma_surplus_cap(
                lead_here, surplus_trap_max_loss, surplus_reserve, in_yose=in_yose, cap=cap, aim_jigo=aim_jigo
            )
        if loc_stddev > 0:
            anchor_txt = ", ".join(
                f"{'last' if i == 0 and last_coords is not None else 'best'}({Move(a, player=player).gtp()})"
                for i, a in enumerate(anchors)
            )
            self._log(f"Locality: anchors=[{anchor_txt}] stddev={loc_stddev:.1f} slack={loc_slack:.2f}")

        # ---- ゲート3: 安全な外し候補があるか（クエリ0本）----
        # プールは visits >= ENIGMA9_POOL_MIN_VISITS まで広げる（二段の漏斗）。
        # 生 loss の cap 判定は浅い候補でも安全側（楽観バイアス＝過小評価なので
        # 生 loss > cap なら真の loss も cap 超え）。真の採否はプローブ検証値で決める
        candidates, n_searched = parity9_build_candidates(
            cands, player=player, min_visits=ENIGMA9_POOL_MIN_VISITS
        )
        stage_hp = None
        own_hp_of = None
        injected = []
        probes = {}
        if report_active:
            # レポート引き下げ ON 時のみ: 親 humanSL を先に取得（同手番の deficit キャッシュを再利用）し、
            # 自然さの床を shortlist / over_pick_fn より前に掛けて空き枠を補充・0 visit の 9段候補も注入する。
            if self._turn_parent_hp is not None and "humanPolicy" in self._turn_parent_hp:
                stage_hp = self._turn_parent_hp
            else:
                _, stage_hp = self._probe_children([], player, parent_hp=True)
                self._turn_parent_hp = stage_hp  # 後で呼ぶ序盤の劣勢が同じ親 humanSL を使う（同条件のクエリ）
            if not stage_hp or "humanPolicy" not in stage_hp:
                self._log("HumanSL unavailable -> best move")
                return self._best_move(f"{self.LABEL}: humanSL unavailable, playing best move.")
            own_hp_of = enigma9_hp_lookup(stage_hp["humanPolicy"], self.game.board_size)
            if min_own_hp > 0:
                kept_cands = []
                n_prefilter_drop = 0
                for c in candidates:
                    hp = own_hp_of(c["gtp"])
                    if c["gtp"] != best_gtp and hp < min_own_hp:
                        n_prefilter_drop += 1
                    else:
                        kept_cands.append(c)
                if n_prefilter_drop:
                    self._log(
                        f"Prefilter: dropped {n_prefilter_drop} candidates below own_hp floor {min_own_hp:.3f}"
                    )
                candidates = kept_cands
        pool = enigma9_admissible(candidates, best_gtp, cap, min_wr)
        n_trusted = sum(1 for c in pool if c.get("visits", 0) >= ENIGMA9_TRUSTED_VISITS)
        self._log(
            f"Pool: cap={cap:.2f} min_wr={min_wr:.0%} admissible={len(pool)} "
            f"(trusted={n_trusted}, of {len(candidates)}, searched>={ENIGMA9_POOL_MIN_VISITS}: {n_searched})"
        )
        if not pool and over_win is None and not report_active:
            swap = None if in_yose else self._deficit_swap(best_gtp, player)
            return swap or self._best_move(
                f"{self.LABEL}: no admissible deviation (cap {cap:.2f}), playing best move."
            )
        # 捨て身の罠の窓が開いている手番は pool が空でも先へ進む（最善手以外が全部 cap の外にある一本道の
        # 局面にも罠は居る＝実局面 game_20260918_004112 d=50・spec §9）。帯にも候補が無ければ下で return する
        shortlist = self._shortlist(pool)
        if gamble_on and len(shortlist) < ENIGMA9_SHORTLIST - 1 + ENIGMA9_GAMBLE_PROBE_EXTRA:
            # 基底の shortlist は安い順 7 手＝互角の序盤では賭け罠の帯（vloss 0.6〜cap）を一度も
            # 調べない。窓の中だけ難解＋と同じ spread で高い帯まで見る（難解＋で probe_extra >= 4 なら
            # ここには来ない。pool が小さければ spread も全候補を返すだけ）
            shortlist = enigma9_shortlist_spread(pool, ENIGMA9_SHORTLIST - 1, ENIGMA9_GAMBLE_PROBE_EXTRA)
            g_added = shortlist[ENIGMA9_SHORTLIST - 1 :]
            if g_added:
                self._log(
                    f"Gamble: probe spread +{len(g_added)} "
                    f"{[(c['gtp'], round(c['loss'], 2)) for c in g_added]}"
                )

        # ---- 捨て身の罠の追加プローブ（窓が開いている手番だけ）----
        # 通常上限の外側〜over_cap の候補を生 loss で等間隔に選ぶ（生 loss は両側に外れるので帯を
        # RAW_MARGIN ぶん広げる）。勝率フロアは見ない。採否は子局面プローブの検証値で決める
        over_picks = []
        if over_win is not None:
            over_cap, over_ceiling = over_win
            # 劣勢演出の罠は帯「応じられた後のリードが [−deficit, upper)」＝損失 (lead − upper, lead + deficit] を
            # 直接ねらう（通常上限の内側にも帯が掛かる小差の手番があるので下端は cap ではなく lead から決める）
            over_lo = (lead_now - over_upper) if under_on else cap
            over_k = int(self._setting("underdog_probes" if under_on else "overdraft_probes"))
            over_tag = "Underdog" if under_on else "Overdraft"
            over_pick_fn = enigma9_underdog_probe_picks if under_on else enigma9_overdraft_probe_picks
            over_kw = {}
            if under_on and report_active and own_hp_of is not None:
                # 束 ON: 9段がほぼ打たない手（hp < 1%）に劣勢演出の罠のプローブ枠を使わない
                over_kw = {"hp_of": own_hp_of, "min_hp": ENIGMA_REPORT_UNDERDOG_MIN_HP}
            over_picks = over_pick_fn(
                candidates, best_gtp, {c["gtp"] for c in shortlist},
                over_lo - ENIGMA9_OVERDRAFT_RAW_MARGIN, over_cap + ENIGMA9_OVERDRAFT_RAW_MARGIN,
                over_k, **over_kw,
            )
            self._log(
                f"{over_tag}: window lead={lead_now:.2f} cap={cap:.2f} over_cap={over_cap:.2f} "
                f"ceiling={over_ceiling:.2f} probes +{len(over_picks)} "
                f"{[(c['gtp'], round(c['loss'], 2)) for c in over_picks]}"
            )

        # ---- 余剰リードの罠の追加プローブ（レポート引き下げ ON・余剰の上限が通常上限 cap より広い手番だけ）----
        # 生 loss が cap を超える手は通常の候補から外れるので、ヨセ（cap = max_loss）などでは出口が許す余剰リードの罠を
        # 注入（hp 上位）に入った手しか検証していなかった。ここで調べた手は出口の在庫（verified_all）にだけ回し、
        # 通常の net 比較・罠の経路には入れない＝選ぶ手が変わるのは出口が働く手番だけ
        surplus_picks = []
        if report_active:
            existing_gtps = {c["gtp"] for c in shortlist} | {c["gtp"] for c in over_picks} | {best_gtp}
            surplus_picks = enigma_surplus_probe_picks(
                candidates, best_gtp, existing_gtps, cap, surplus_cap, own_hp_of, min_wr
            )
            if surplus_picks:
                self._log(
                    f"Surplus: lead={lead_here:.2f} cap={cap:.2f} surplus_cap={surplus_cap:.2f} probes "
                    f"+{len(surplus_picks)} {[(c['gtp'], round(c['loss'], 2)) for c in surplus_picks]}"
                )
                existing_gtps |= {c["gtp"] for c in surplus_picks}
            last_resort = self._last_resort_rule()
            if last_resort is not None and own_hp_of(best_gtp) < forced_hp_guard:
                # 9路の最後の差し替えの候補: 通常の上限 cap の外も読む（surplus と同じく出口の在庫にだけ回す）
                more = enigma_surplus_probe_picks(
                    candidates, best_gtp, existing_gtps, cap, last_resort["max_loss"], own_hp_of, min_wr,
                    k=last_resort["probes"], min_hp=last_resort["min_hp"],
                )
                if more:
                    self._log(f"Last resort: probes +{len(more)} {[(c['gtp'], round(c['loss'], 2)) for c in more]}")
                    surplus_picks = surplus_picks + more
                    existing_gtps |= {c["gtp"] for c in more}
            wide = (
                surplus_cap > 0 and lead_here is not None
                and lead_here - surplus_reserve >= ENIGMA_REPORT_INJECT_WIDE_SURPLUS
            )
            injected = enigma_inject_human_candidates(
                existing_gtps, best_gtp, own_hp_of, self.game.board_size,
                top_k=ENIGMA_REPORT_INJECT_TOP_K_WIDE if wide else ENIGMA_REPORT_INJECT_TOP_K,
            )
            if injected:
                self._log(
                    f"Inject: +{len(injected)} 9d candidates {[c['gtp'] for c in injected]}"
                )

        if not pool and not over_picks and not surplus_picks and not injected:
            if deferred_deficit:
                deficit = self._opening_deficit_move(player)  # 後へ回した序盤の劣勢（出口と差し替えが _deficit_entries を読む）
                if deficit is not None:
                    return deficit
            if report_active and self._deficit_entries:
                fb_entries = [
                    {
                        **dc,
                        "lead_after": dc.get("lead_after", dc.get("lead")),
                        "prox": dc.get(
                            "prox",
                            enigma9_locality(Move.from_gtp(dc["gtp"]).coords, anchors, loc_stddev)
                            if dc["gtp"] != "pass" else 0.0,
                        ),
                    }
                    for dc in self._deficit_entries
                ]
                rf = self._try_report_fallback(
                    fb_entries, best_gtp, lead=lead_here, target=target, in_yose=in_yose,
                    min_wr=min_wr, surplus_trap_max_loss=surplus_trap_max_loss,
                    forced_hp_guard=forced_hp_guard, need_acc_drop=need_acc_drop,
                    min_own_hp=min_own_hp, player=player, probes=self._turn_probe_cache,
                    cap=cap, aim_jigo=aim_jigo,
                )
                if rf is not None:
                    return rf
            swap = None if in_yose else self._deficit_swap(best_gtp, player)
            return swap or self._best_move(
                f"{self.LABEL}: no admissible deviation (cap {cap:.2f}), playing best move."
            )

        # ---- 子局面プローブ + 親局面 humanSL（自手の意外さ用）を1バッチで並列発行 ----
        # 親 humanSL を逐次で待ってからプローブを発行する旧形は、humanPolicy が
        # root NN の出力で visits に依存しない以上まるごと無駄（詳細は
        # _probe_children の docstring）。判定に使う値は不変
        best_cand = next((c for c in candidates if c["gtp"] == best_gtp), None)
        probe_items = ([best_cand] if best_cand else []) + shortlist + over_picks + surplus_picks + injected
        if report_active:
            missing_gtps = [c["gtp"] for c in probe_items if c["gtp"] not in self._turn_probe_cache]
            if missing_gtps:
                new_probes, _ = self._probe_children(missing_gtps, player)
                self._turn_probe_cache.update(new_probes)
            probes = self._turn_probe_cache
        elif min_own_hp > 0:
            # 自然さの床が ON なら親 humanSL を先に取り、床で落ちると決まっている候補の子局面は読まない。落とす手は
            # 読んだ後に落としていたときと同じ＝空いた枠に別の候補を入れない（入れると選ぶ手が変わる）
            _, stage_hp = self._probe_children([], player, parent_hp=True)
        else:
            probes, stage_hp = self._probe_children([c["gtp"] for c in probe_items], player, parent_hp=True)
        if not stage_hp or "humanPolicy" not in stage_hp:
            self._log("HumanSL unavailable -> best move")
            return self._best_move(f"{self.LABEL}: humanSL unavailable, playing best move.")
        if own_hp_of is None:
            own_hp_of = enigma9_hp_lookup(stage_hp["humanPolicy"], self.game.board_size)
        if min_own_hp > 0 and not report_active:
            kept = []
            for c in probe_items:
                own_hp = own_hp_of(c["gtp"])
                if c["gtp"] != best_gtp and own_hp < min_own_hp:
                    self._log(
                        f"Drop {c['gtp']}: own hp {own_hp:.3f} < floor {min_own_hp:.3f} (raw {c['loss']:.2f}, not probed)"
                    )
                else:
                    kept.append(c)
            probe_items = kept
            probes, _ = self._probe_children([c["gtp"] for c in probe_items], player)

        # ---- スコアリング（損失・勝率は子局面プローブの検証値で確定）----
        # 親解析で浅くしか読まれなかった候補の生 loss は楽観的なので、採否は
        # 同 visits の独立子局面解析同士の差（検証済み損失）と着手後勝率で決める
        best_pr = probes.get(best_gtp) or {}
        best_lead_after, _ = enigma9_verified_metrics(best_pr.get("clean"), player)
        if best_lead_after is None:
            self._log("Best-move probe unavailable -> best move")
            return self._best_move(f"{self.LABEL}: best-move probe unavailable, playing best move.")

        scored = []
        over_scored = []  # 捨て身の罠: 検証済み損失が cap を超えた候補（窓が開いている手番だけ）
        verified_all = []  # レポート引き下げ出口用: cap 超え〜surplus_trap_max_loss の検証済み候補も保持
        verified_cap = max(cap, over_win[1] if over_win is not None else 0.0, surplus_trap_max_loss, surplus_cap)
        if report_active and self._last_resort_rule() is not None:
            verified_cap = max(verified_cap, self._last_resort_rule()["max_loss"])
        surplus_extra = {c["gtp"] for c in surplus_picks}  # 余剰リードの罠の追加プローブ（出口の在庫専用）
        # 劣勢演出の罠の追加プローブは罠の候補にだけ回す（検証済み損失が cap の内側でも通常の net 比較・賭け罠
        # には参加させない）＝資格のある罠が無い手番の選択は OFF と同じ候補集合で決まる
        under_extra = {c["gtp"] for c in over_picks} if under_on else set()
        for c in probe_items:
            pr = probes.get(c["gtp"]) or {}
            clean, hp_child = pr.get("clean"), pr.get("hp")
            if not clean or not clean.get("moveInfos") or not hp_child or "humanPolicy" not in hp_child:
                self._log(f"Probe incomplete for {c['gtp']} -> dropped")
                continue
            lead_after, wr_after = enigma9_verified_metrics(clean, player)
            if lead_after is None:
                self._log(f"No verified lead for {c['gtp']} -> dropped")
                continue
            vloss = best_lead_after - lead_after
            own_hp = own_hp_of(c["gtp"])
            over_route = False
            over_cap_drop = False
            if c["gtp"] != best_gtp:
                if c["gtp"] in surplus_extra:
                    # 余剰リードの罠の追加プローブ: 出口の在庫にだけ回す（検証済み損失が cap の内側でも net 比較には入れない）
                    if vloss > verified_cap:
                        self._log(
                            f"Drop {c['gtp']}: verified loss {vloss:.2f} > surplus cap {verified_cap:.2f} "
                            f"(raw {c['loss']:.2f}, v{c.get('visits', 0)})"
                        )
                        continue
                    over_cap_drop = True
                elif vloss > cap:
                    if over_win is None or vloss > over_win[1]:
                        if report_active and vloss <= verified_cap:
                            over_cap_drop = True
                        else:
                            self._log(
                                f"Drop {c['gtp']}: verified loss {vloss:.2f} > cap {cap:.2f} "
                                f"(raw {c['loss']:.2f}, v{c.get('visits', 0)})"
                            )
                            continue
                    else:
                        over_route = True  # 捨て身の罠の候補。勝率フロアは見ない（意図して 50% を割る手）
                elif wr_after is not None and wr_after < min_wr:
                    if not under_on:
                        self._log(
                            f"Drop {c['gtp']}: verified wr {wr_after:.1%} < floor {min_wr:.0%}"
                        )
                        continue
                    over_route = True  # 劣勢演出の罠: 上限の内側でも勝率フロア未満の手は罠の候補として残す
                elif c["gtp"] in under_extra:
                    over_route = True  # 劣勢演出の罠の追加プローブ: 上限の内側でも通常の比較には入れない
            replies, best_reply = enigma9_reply_table(clean["moveInfos"], opponent)
            if not replies:
                self._log(f"No reply table for {c['gtp']} -> dropped")
                continue
            hp_of = enigma9_hp_lookup(hp_child["humanPolicy"], self.game.board_size)
            e_punish, coverage = enigma9_expected_punish(replies, hp_of)
            findability = enigma9_reply_findability(replies, hp_of)
            prox = enigma9_locality(Move.from_gtp(c["gtp"]).coords, anchors, loc_stddev)
            if over_cap_drop:
                verified_all.append(
                    {**c, "loss": vloss, "raw_loss": c["loss"], "lead_after": lead_after, "wr_after": wr_after,
                     "e": e_punish, "cov": coverage, "find": findability, "own_hp": own_hp,
                     "reply": best_reply, "prox": prox}
                )
                res_why = "surplus probe" if c["gtp"] in surplus_extra else f"> cap {cap:.2f}"
                self._log(
                    f"Reserve {c['gtp']}: vloss={vloss:.2f} {res_why} (la={lead_after:+.2f}, "
                    f"E={e_punish:.2f}, find_hp={findability:.3f}, own_hp={own_hp:.3f})"
                )
                continue
            if over_route:
                e_fooled, p_fooled = enigma9_fooled_punish(replies, hp_of)
                over_entry = {
                    **c, "loss": vloss, "raw_loss": c["loss"], "lead_after": lead_after, "wr_after": wr_after,
                    "e": e_punish, "e_fooled": e_fooled, "p_fooled": p_fooled, "find": findability,
                    "own_hp": own_hp, "reply": best_reply, "prox": prox,
                }
                over_scored.append(over_entry)
                if report_active:
                    verified_all.append(over_entry)
                wr_txt = "n/a" if wr_after is None else f"{wr_after:.1%}"
                self._log(
                    f"Over {c['gtp']}: vloss={vloss:.2f} (raw {c['loss']:.2f}) la={lead_after:+.2f} wr={wr_txt} "
                    f"E={e_punish:.2f} Ef={e_fooled:.2f} p_fooled={p_fooled:.0%} find_hp={findability:.3f} "
                    f"reply={best_reply} own_hp={own_hp:.3f}"
                )
                continue
            entry_w_own = 0.0 if (report_active and c["gtp"] == best_gtp) else w_own
            entry_w_nat = None
            if report_active and not keep_own_rare:
                # レポート引き下げ ON（第2世代 Task 2）: own_rare の代わりに擬装自然度（挑戦者だけ・ヨセは 0）、
                # reply_rare は E < 1.0 で減らす。OFF は従来の net＝ビット同一
                entry_w_own = 0.0
                entry_w_nat = 0.0 if (c["gtp"] == best_gtp or in_yose) else ENIGMA_REPORT_W_DECEPTIVE_NAT
                net = enigma9_deceptive_natural_score(
                    vloss, e_punish, findability, own_hp, w_nat=entry_w_nat, cost_weight=net_cost_weight,
                    locality=prox,
                )
            else:
                net = enigma9_net_score(
                    vloss, e_punish, findability, own_hp, w_own=entry_w_own, cost_weight=net_cost_weight,
                    locality=prox,
                )
            entry = {**c, "loss": vloss, "raw_loss": c["loss"], "wr_after": wr_after,
                     "e": e_punish, "cov": coverage, "find": findability,
                     "own_hp": own_hp, "reply": best_reply, "net": net, "prox": prox}
            if under_on or report_active:
                entry.update(lead_after=lead_after)
            if under_on:
                # 劣勢演出の罠は通常上限の内側の挑戦者も資格を見る（小差のリードでは帯が上限の内側に掛かる）
                e_fooled, p_fooled = enigma9_fooled_punish(replies, hp_of)
                entry.update(e_fooled=e_fooled, p_fooled=p_fooled)
            scored.append(entry)
            if report_active:
                verified_all.append(entry)
            wr_txt = "n/a" if wr_after is None else f"{wr_after:.1%}"
            self._log(
                f"Score {c['gtp']}: vloss={vloss:.2f} (raw {c['loss']:.2f}) wr={wr_txt} "
                f"E={e_punish:.2f} cov={coverage:.2f} find_hp={findability:.3f} "
                f"own_hp={own_hp:.3f} (w_own={entry_w_own:.1f}) prox={prox:.2f} reply={best_reply} net={net:.2f}"
                + ("" if entry_w_nat is None else f" w_nat={entry_w_nat:.2f}")
            )

        if over_win is not None:
            # 捨て身の罠: 資格（応じられた後のリードの帯・応手の見つけにくさ・引っかかった後のリード）の
            # ある候補が居れば、net 比較・net_margin・局所性・ΔE 床・勝率フロアを通さずに打つ
            o_upper = over_upper
            if under_on:
                # 劣勢演出の罠: 資格は捨て身の罠と同じ＋ ΔE の下限。通常上限の内側の挑戦者も対象
                o_deficit, o_floor = under_deficit, ENIGMA9_UNDERDOG_MIN_FOOLED_LEAD
                o_best = next((c for c in scored if c["gtp"] == best_gtp), None)
                o_pool = over_scored + [c for c in scored if c["gtp"] != best_gtp]
                under_kw = {}
                if report_active:
                    # 束 ON: hp < 1% の手で劣勢を演出しない・同じくらいの罠なら自然な手（擬装自然度と同じ尺度）
                    under_kw = {"min_own_hp": ENIGMA_REPORT_UNDERDOG_MIN_HP, "nat_w": ENIGMA_REPORT_W_DECEPTIVE_NAT}
                o_pick, o_quals = enigma9_underdog_pick(
                    o_pool, None if o_best is None else o_best["e"], o_deficit, o_upper, o_floor, over_win[1],
                    **under_kw,
                )
                o_name = "underdog trap"
            else:
                o_deficit = float(self._setting("overdraft_deficit"))
                o_floor = float(self._setting("overdraft_min_fooled_lead"))
                o_pool = over_scored
                o_pick, o_quals = enigma9_overdraft_pick(o_pool, o_deficit, o_upper, o_floor, over_win[1])
                o_name = "overdraft trap"
            self._log(
                f"{over_tag}: band=[{-o_deficit:.1f}, {o_upper:.1f}) fooled>={o_floor:.1f} "
                f"scored={len(o_pool)} qualifiers="
                f"{[(c['gtp'], round(c['lead_after'], 2), round(c['fooled_lead'], 2)) for c in o_quals]}"
            )
            if o_pick is not None:
                self._log(
                    f"{over_tag}: played {o_pick['gtp']} (answered {o_pick['lead_after']:+.2f}, "
                    f"fooled {o_pick['fooled_lead']:+.2f}, vloss={o_pick['loss']:.2f}, E={o_pick['e']:.2f}, "
                    f"find_hp={o_pick['find']:.3f}, p_fooled={o_pick['p_fooled']:.0%}, own_hp={o_pick.get('own_hp', 0.0):.3f}) "
                    f"instead of {best_gtp}"
                )
                self._start_ponder(o_pick["gtp"], probes.get(o_pick["gtp"]), player)
                self.ring_decision = {"kind": "underdog" if under_on else "overdraft", "trap": True}
                return (
                    Move.from_gtp(o_pick["gtp"], player=player),
                    f"{self.LABEL}: {o_name} {o_pick['gtp']} (verified loss {o_pick['loss']:.2f}, "
                    f"lead {o_pick['lead_after']:+.2f} if answered correctly, {o_pick['fooled_lead']:+.2f} if the "
                    f"opponent falls for it, reply findability {o_pick['find']:.1%}) instead of {best_gtp}.",
                )

        if deferred_deficit:
            # 劣勢演出の罠を打たなかった手番だけ、後へ回した序盤の劣勢を試す（子局面はこの手番のキャッシュを使う）
            deficit = self._opening_deficit_move(player)
            if deficit is not None:
                return deficit

        if gamble_on:
            # 賭け罠: 資格（勝率フロア・ΔE・応手の見つけにくさ）のある挑戦者が居れば、net 比較・
            # net_margin・局所性の同点帯・難解＋の ΔE 床を通さずに打つ（`enigma9_gamble_pick`）
            g_floor = float(self._setting("gamble_min_winrate"))
            g_min_de = float(self._setting("gamble_min_delta_e"))
            g_pick, g_quals = enigma9_gamble_pick(scored, best_gtp, g_floor, g_min_de)
            self._log(
                f"Gamble: window depth={self.cn.depth} < {gamble_until} floor={g_floor:.0%} "
                f"min_dE={g_min_de:.2f} qualifiers="
                f"{[(c['gtp'], round(c['d_e'], 2), round(c['loss'], 2), round(c['wr_after'], 3)) for c in g_quals]}"
            )
            if g_pick is not None:
                self._log(
                    f"Gamble: played {g_pick['gtp']} (dE={g_pick['d_e']:+.2f}, vloss={g_pick['loss']:.2f}, "
                    f"wr={g_pick['wr_after']:.1%}, find_hp={g_pick['find']:.3f}, u={g_pick['u']:.2f}) "
                    f"instead of {best_gtp}"
                )
                self._start_ponder(g_pick["gtp"], probes.get(g_pick["gtp"]), player)
                self.ring_decision = {"kind": "gamble", "trap": True}
                return (
                    Move.from_gtp(g_pick["gtp"], player=player),
                    f"{self.LABEL}: gamble trap {g_pick['gtp']} (verified loss {g_pick['loss']:.2f}, "
                    f"expected punish {g_pick['e']:.2f} = +{g_pick['d_e']:.2f} over best, "
                    f"reply findability {g_pick['find']:.1%}, "
                    f"wr if answered correctly {g_pick['wr_after']:.1%}) instead of {best_gtp}.",
                )

        best_e = next((c["e"] for c in scored if c["gtp"] == best_gtp), None)  # 輪の「罠」表示用（記録のみ）
        all_scored = scored  # 自然な手への差し替えは ΔE 床を通す前のエントリから選ぶ（`enigma9_natural_pick`）
        scored, _dropped = self._filter_challengers(scored, best_gtp)
        chosen, band = enigma9_choose_local(scored, best_gtp, margin, loc_slack, loc_stddev)
        if band:
            self._log(
                f"Band: {len(band)} within slack {loc_slack:.2f} of top net -> "
                f"nearest {chosen['gtp'] if chosen else 'none'}"
                + (f" (prox {chosen['prox']:.2f}, net {chosen['net']:.2f})" if chosen else "")
            )
        if chosen is None:
            # ---- 点差の許容（難解＋ `near_margin`・既定 0＝OFF・ヨセ前のみ）----
            # 最善手が net 競争に勝った手番でも、net の差が margin 以内で「罠度 E が最善手以上」かつ「正しい受けを
            # 見つける確率 find_hp が最善手以下」の挑戦者（ΔE 床を通った手だけ）が居ればその手を打つ＝相手の受けを
            # 易しくせずに最善手の手数を減らす（spec 2026-12-17-enigma-best-reduction-design.md）。損失の上限（cap）と
            # 勝率フロアはスコアリングで通過済み。ヨセは target を守る局面なので従来どおり最善手
            near_margin = 0.0 if in_yose else float(self._near_margin() or 0.0)
            near = enigma9_near_pick(scored, best_gtp, near_margin)
            if near is not None:
                best_entry = next(c for c in scored if c["gtp"] == best_gtp)
                wr_txt = "n/a" if near.get("wr_after") is None else f"{near['wr_after']:.1%}"
                self._log(
                    f"Near: played {near['gtp']} (net={near['net']:.2f} vs best {best_entry['net']:.2f}, "
                    f"margin {near_margin:.2f}, E={near['e']:.2f} >= {best_entry['e']:.2f}, "
                    f"find_hp={near['find']:.3f} <= {best_entry['find']:.3f}, vloss={near['loss']:.2f}, "
                    f"wr={wr_txt}) instead of {best_gtp}"
                )
                self._start_ponder(near["gtp"], probes.get(near["gtp"]), player)
                delta_e = near["e"] - best_entry["e"]
                self.ring_decision = {
                    "kind": "near", "delta_e": delta_e, "trap": self._ring_trap(delta_e, near["e"], near["find"]),
                }
                return (
                    Move.from_gtp(near["gtp"], player=player),
                    f"{self.LABEL}: near-tie deviation to {near['gtp']} (verified loss {near['loss']:.2f}, "
                    f"expected punish {near['e']:.2f} >= best {best_entry['e']:.2f}, reply findability "
                    f"{near['find']:.1%} <= best {best_entry['find']:.1%}, wr {wr_txt}) instead of {best_gtp}.",
                )
            if report_active:
                seen_gtps = {c["gtp"] for c in verified_all}
                fb_entries = list(verified_all)
                for dc in self._deficit_entries:
                    if dc["gtp"] not in seen_gtps:
                        fb_entries.append({
                            **dc,
                            "lead_after": dc.get("lead_after", dc.get("lead")),
                            "prox": dc.get(
                                "prox",
                                enigma9_locality(Move.from_gtp(dc["gtp"]).coords, anchors, loc_stddev)
                                if dc["gtp"] != "pass" else 0.0,
                            ),
                        })
                rf = self._try_report_fallback(
                    fb_entries, best_gtp, lead=lead_here, target=target, in_yose=in_yose,
                    min_wr=min_wr, surplus_trap_max_loss=surplus_trap_max_loss,
                    forced_hp_guard=forced_hp_guard, need_acc_drop=need_acc_drop,
                    min_own_hp=min_own_hp, player=player, probes=probes,
                    cap=cap, aim_jigo=aim_jigo,
                )
                if rf is not None:
                    return rf
            # ---- 自然な手への差し替え（難解＋ `mid_natural_loss` / `yose_natural_loss`・既定 0＝OFF）----
            # 最善手が罠でない（E が小さい）か、罠の質が落ちない相手がいる手番だけ、ほぼ損のない自然な手へ替える
            # （spec 2026-12-17-enigma-best-reduction-design.md §7）。損の上限 cap（ヨセは目標差を守る予算）と勝率フロアは
            # スコアリングで通過済み
            phase = "yose" if in_yose else "mid"
            natural_loss = float(self._natural_loss(phase) or 0.0)
            trap_e = ENIGMA9_NATURAL_TRAP_E
            # 勝勢の差し替え（難解＋ `winning_natural_lead`・既定 0＝OFF・spec §8）: リードが設定値以上なら、最善手が罠でも
            # 損 winning_natural_loss 以内の自然な手へ替える（罠の条件を外すだけで、損の検証・cap・勝率フロア・選び方は同じ）
            win_lead, win_loss = self._winning_natural()
            lead_here = yose_lead if in_yose else lead_now
            nat_pool = all_scored
            if win_lead > 0 and win_loss > 0 and lead_here is not None and lead_here >= win_lead:
                natural_loss = max(natural_loss, win_loss)
                trap_e = math.inf
                phase += " winning"
                if report_active:
                    # レポート引き下げ ON: 最善手が罠なら、同じくらい受けにくい罠（19路は E >= 0.7 × 最善手・13路は
                    # クラス属性 TRAP_KEEP で緩めた条件）にしか替えない（`enigma_report_keep_trap`・2026-12-21 第2世代）。
                    # OFF は従来どおり罠でも替える
                    nat_pool = enigma_report_keep_trap(all_scored, best_gtp, getattr(self, "TRAP_KEEP", None))
            if natural_loss > 0:
                min_hp = self._natural_min_hp()
                best_entry = next((c for c in all_scored if c["gtp"] == best_gtp), None)
                # 歯止め: 最善手が 9段のほぼ必ず打つ手（受けなど）なら替えない（序盤の委譲と同じ基準。レポート引き下げ ON は
                # forced_hp_guard＝第3世代 Task A で統一）
                forced = best_entry is not None and best_entry["own_hp"] >= forced_hp_guard
                if report_active and best_entry is not None:
                    # レポート引き下げ ON: 受けやすい手（find_hp > max(0.5, 最善手)）へは替えない（第3世代 Task A。
                    # 最善手が罠でない手番の `enigma9_natural_pick` は find_hp を見ないので、全経路の「受けやすいタダ損の禁止」をここで掛ける）
                    easy_cap = max(ENIGMA_REPORT_EASY_FIND, best_entry["find"])
                    nat_pool = [c for c in nat_pool if c["gtp"] == best_gtp or c["find"] <= easy_cap + 1e-9]
                pick = None if forced else enigma9_natural_pick(
                    nat_pool, best_gtp, natural_loss, min_hp, trap_e=trap_e
                )
                if pick is not None:
                    wr_txt = "n/a" if pick.get("wr_after") is None else f"{pick['wr_after']:.1%}"
                    self._log(
                        f"Natural: played {pick['gtp']} ({phase}, vloss={pick['loss']:.2f}, "
                        f"E={pick['e']:.2f} vs best {best_entry['e']:.2f}, find_hp={pick['find']:.3f} vs "
                        f"{best_entry['find']:.3f}, own_hp={pick['own_hp']:.3f}, wr={wr_txt}) instead of {best_gtp}"
                    )
                    self._start_ponder(pick["gtp"], probes.get(pick["gtp"]), player)
                    delta_e = pick["e"] - best_entry["e"]
                    self.ring_decision = {
                        "kind": "natural", "phase": phase, "delta_e": delta_e,
                        "trap": self._ring_trap(delta_e, pick["e"], pick["find"]),
                    }
                    return (
                        Move.from_gtp(pick["gtp"], player=player),
                        f"{self.LABEL}: natural move {pick['gtp']} (verified loss {pick['loss']:.2f}, expected punish "
                        f"{pick['e']:.2f} vs best {best_entry['e']:.2f}, 9d policy {pick['own_hp']:.1%}, wr {wr_txt}) "
                        f"instead of {best_gtp}.",
                    )
                unprobed = [
                    c["gtp"] for c in pool
                    if c["gtp"] not in probes and c["loss"] <= natural_loss and own_hp_of(c["gtp"]) >= min_hp
                ]
                best_e_txt = "n/a" if best_entry is None else f"{best_entry['e']:.2f}"
                if forced:
                    self._log(
                        f"Natural: none ({phase}, {best_gtp} is a near-forced 9d move, hp={best_entry['own_hp']:.0%})"
                    )
                else:
                    self._log(f"Natural: none ({phase}, best E={best_e_txt}, unprobed={unprobed})")
            swap = None if in_yose else self._deficit_swap(best_gtp, player)
            if swap is not None:
                return swap
            self._log("Best move wins the confusion race -> best move")
            self._start_ponder(best_gtp, probes.get(best_gtp), player)
            return self._best_move(
                f"{self.LABEL}: best move is also the most confusing in budget, playing it."
            )

        wr_txt = "n/a" if chosen.get("wr_after") is None else f"{chosen['wr_after']:.1%}"
        self._log(
            f"Deviate: played {chosen['gtp']} (net={chosen['net']:.2f}, vloss={chosen['loss']:.2f}, "
            f"E={chosen['e']:.2f}, find_hp={chosen['find']:.3f}, prox={chosen.get('prox', 1.0):.2f}, "
            f"wr={wr_txt}) instead of {best_gtp}"
        )
        self._start_ponder(chosen["gtp"], probes.get(chosen["gtp"]), player)
        # 通常の外しは「相手の期待損失 E が最善手より TRAP_MIN_DELTA_E 目以上大きい」ときだけ罠と表示する
        # （珍しいだけで E が増えない外しは無印）
        delta_e = None if best_e is None else chosen["e"] - best_e
        self.ring_decision = {
            "kind": "deviate",
            "delta_e": delta_e,
            "trap": self._ring_trap(delta_e, chosen["e"], chosen["find"]),
        }
        return (
            Move.from_gtp(chosen["gtp"], player=player),
            f"{self.LABEL}: deviated to {chosen['gtp']} (verified loss {chosen['loss']:.2f}, "
            f"expected punish {chosen['e']:.2f}, reply findability {chosen['find']:.1%}, "
            f"own hp {chosen['own_hp']:.1%}, wr {wr_txt}) instead of {best_gtp} "
            f"to deny the opponent familiar shapes.",
        )


@register_strategy(AI_ENIGMA_13)
class Enigma13Strategy(Enigma9Strategy):
    """13路専用「難解」戦略（Enigma9Strategy の盤サイズ・設定キー・既定値差し替え版）。

    選択パイプライン（二段の漏斗 → 子局面プローブの同深さ検証 → net 比較）・
    勝勢時の消費モード・ヨセの余剰予算・フェイルセーフはすべて 9 路版と共通。
    差分は既定値だけ:

    - max_loss 1.5（GUI 候補値の天井 3.0）: 「2目以上の損失手は打たない」は挽回が
      難しい 9 路の要件で、13 路は悪手フィルタの盤サイズ比（NORMAL 3.3→5.6 ≒ ×1.7）に
      合わせて上限を広げる
    - large_lead_max_loss 8.0: jigo の 13/19 路既定（`jigo_large_lead_max_loss`）と同値
    - endgame_move 75 / unsettled_max 16: 13 路の対局長（〜120手）と盤点数
      （169 ≒ 9 路の 2.1 倍・未確定点 ≒ 盤の 10%）へのスケール。ヨセ判定は
      手数 AND 未確定点なので、手数側が早めでも未確定点条件が早すぎる切替を防ぐ
    """

    BOARD_LEN = 13
    KEY_PREFIX = "enigma13"
    LABEL = "Enigma13"
    SETTING_DEFAULTS = {
        "max_loss": 1.5,
        "large_lead_max_loss": 8.0,
        "min_winrate": 0.3,
        "net_margin": 0.0,
        "endgame_move": 75,
        "unsettled_max": 16,
        "target_score": 2.0,
        "aim_jigo": False,
        "opening_humanstyle_moves": 20,   # 序盤 N 手を HumanStyle 9段で打つ（0=OFF）
        "locality_stddev": ENIGMA9_LOCALITY_STDDEV,   # 局所性 σ（0=OFF）。spec 2026-08-25-enigma-locality-design.md
        "locality_slack": ENIGMA9_LOCALITY_SLACK,    # 同点帯の幅（目相当）
        "gamble_until_move": 0,          # 序盤の賭け罠の窓（手数未満で発動・0=OFF）。spec 2026-09-17-enigma-gamble-design.md
        "gamble_min_winrate": 0.35,      # 賭け罠: 正しく応じられた場合の勝率の下限
        "gamble_min_delta_e": 0.5,       # 賭け罠: 罠とみなす E の上積み（目）
        "overdraft_deficit": 0.0,            # 捨て身の罠: 最大ビハインド（目・0=OFF）。spec 2026-09-18-enigma-overdraft-design.md
        "overdraft_answered_max": 0.0,       # 捨て身の罠: 応じられた後のリードの上限（0=必ずマイナス・99=目標差未満）
        "overdraft_min_fooled_lead": 2.0,    # 捨て身の罠: 引っかかった場合に残るリードの下限（目）
        "overdraft_probes": 6,               # 捨て身の罠: 追加プローブ数
        "underdog_until_move": 0,            # 劣勢演出の罠の窓（手数未満で発動・0=OFF）。spec 2026-11-17-enigma-underdog-design.md
        "underdog_deficit": 2.0,             # 劣勢演出の罠: 応じられた場合の最大ビハインド（目）
        "underdog_probes": 6,                # 劣勢演出の罠: 追加プローブ数
        "min_own_hp": 0.0,                   # 自然さの床: 外す先に要る 9段 humanPolicy の下限（0=OFF）。spec 2026-12-17-enigma-natural-floor-design.md
    }


class EnigmaPlusMixin:
    """「難解＋」（9/13/19路共通）の差分。基底の難解（Enigma9/13/19Strategy）に先置きして使う。

    差分は3フックだけで、選択パイプライン・消費モード・ヨセ予算・先読み・フェイルセーフは基底と共通
    （`generate_move` は非オーバーライド）。既存の難解 9/13/19 路は基底フックが従来動作＝ビット同一。

    1. **罠探索の拡張** `_shortlist` / `_ponder_wave2_targets`（spec 追記12-2）: 子局面プローブの挑戦者を
       「安い順 7 手」＋「残りの admissible 候補から loss の範囲で等間隔に `probe_extra` 手」にする
       （`enigma9_shortlist_spread`）。従来は cap 5 目の手番でも 2 目より高い手を調べておらず、E>=2 の罠は
       高い帯に多い（実測は `ENIGMA9_PROBE_EXTRA` のコメント）。代金の上限（cap・勝率フロア・cost_weight）は
       変えない。先読み wave2 も同じ規則で温めるので、的中時の即着手は保たれる。
    2. **ΔE 床** `_filter_challengers`（spec 追記12）: スコアリング済みの挑戦者を選択関数に渡す前に
       「E − 最善手の E >= `min_delta_e`」または「vloss <= `cheap_loss`」に絞る（`enigma9_delta_e_filter`）。
       rarity だけで払う外し（最善手より E が低いのに 3〜7 目払う）を止め、予算を本物の罠に回す。

    実測（2026-09-02・13路）: 難解 5 局 vs 難解＋ 3 局で 打った手の E 平均/手 1.37 → 1.97、相手の実損失
    平均/手 1.90 → 2.90（2 目以上の失着 28% → 56%）、払った vloss 平均/手 0.72 → 0.59（spec 追記12-3。
    局数が少なく相手も違うので方向の確認）。9路・19路は同じ機構を既定値そのままで展開（未校正）。

    3. **接戦の損の重み** `_net_price`（spec 2026-12-17-enigma-best-reduction-design.md・既定 OFF）: ヨセ前の
       net の損失項の重みを min(cost_weight, `close_cost_weight`) に下げる（ログ `Close price:`）。
    4. **点差の許容** `_near_margin`（同 spec・既定 OFF）: 最善手が net 競争に勝った手番（ヨセ前）で、net の差が
       `near_margin` 以内かつ E が最善手以上・find_hp が最善手以下の挑戦者へ替える（`enigma9_near_pick`・ログ `Near:`）。
    5. **自然な手への差し替え** `_natural_loss`（同 spec §7・既定 OFF）: 最善手を打つ手番のうち失う罠が無い手番だけ、
       損が設定値以内の自然な手（9段 humanPolicy が `natural_min_hp` 以上）へ替える。序盤の 9段委譲・中盤・ヨセで
       別々の上限 `opening_natural_loss` / `mid_natural_loss` / `yose_natural_loss`（`enigma9_natural_pick`・ログ `Natural:`）。
    6. **勝勢の差し替え** `_winning_natural`（同 spec §8・既定 OFF）: リードが `winning_natural_lead` 目以上の手番は 5 の
       「失う罠が無い」条件を外し、最善手が罠でも損 `winning_natural_loss` 以内の自然な手へ替える（ログ `Natural: … (mid winning`）。

    設定キーは接頭辞 `<KEY_PREFIX>_` で基底の項目をそのまま引き継ぎ（既定値・GUI 候補値も同じ）、
    `PLUS_DEFAULTS` の11項目を足す。`min_delta_e` 0 と `probe_extra` 0（と 3〜6 の既定 OFF）で基底と同一挙動。
    """

    PLUS_DEFAULTS = {
        "min_delta_e": ENIGMA9_MIN_DELTA_E,   # 外しに要求する E の上積み（目）。0=OFF
        "cheap_loss": ENIGMA9_CHEAP_LOSS,     # この vloss 以下の外しは床を免除（目）
        "probe_extra": ENIGMA9_PROBE_EXTRA,   # 罠探索の拡張: 高い帯から等間隔に足すプローブ数。0=従来の8手
        "near_margin": 0.0,          # 点差の許容（net の差・目相当）。0=OFF。spec 2026-12-17-enigma-best-reduction-design.md
        "close_cost_weight": 1.0,    # 接戦の損の重み（net の損失項の重みの上限）。1.0=OFF。同 spec
        "opening_natural_loss": 0.0,  # 自然な手への差し替え: 序盤の 9段委譲で許す損（目）。0=OFF。同 spec §7
        "mid_natural_loss": 0.0,      # 同: 中盤（最善手が罠でない手番）で許す損（目）。0=OFF
        "yose_natural_loss": 0.0,     # 同: ヨセで許す損（目）。0=OFF
        "natural_min_hp": ENIGMA9_NATURAL_MIN_HP,  # 同: 替える先に要る 9段 humanPolicy の下限（勝勢の差し替えも共通）
        "winning_natural_lead": 0.0,  # 勝勢の差し替え: このリード（目）以上なら最善手が罠でも替える。0=OFF。同 spec §8
        "winning_natural_loss": ENIGMA9_WINNING_NATURAL_LOSS,  # 同: 許す損（目）
    }

    def _shortlist(self, pool):
        """罠探索の拡張（spec 追記12-2）: 安い順 7 手＋残りの候補から loss の範囲で等間隔に probe_extra 手。"""
        extra = int(self._setting("probe_extra") or 0)
        out = enigma9_shortlist_spread(pool, ENIGMA9_SHORTLIST - 1, extra)
        added = out[ENIGMA9_SHORTLIST - 1 :]
        if added:
            self._log(
                f"Probe spread: +{len(added)} from the wider loss range "
                f"{[(c['gtp'], round(c['loss'], 2)) for c in added]}"
            )
        return out

    def _ponder_wave2_targets(self, analysis, player):
        """先読み wave2 も同じ spread 規則で温める（cap は予測局面の root lead から消費モードと同じ式で近似）。"""
        extra = int(self._setting("probe_extra") or 0)
        infos = (analysis or {}).get("moveInfos") or []
        root_lead = ((analysis or {}).get("rootInfo") or {}).get("scoreLead")
        cap = None
        if root_lead is not None:
            sign = 1 if player == "B" else -1
            target = ENIGMA9_JIGO_TARGET if bool(self._setting("aim_jigo")) else float(self._setting("target_score"))
            cap, _cw, _budget = enigma9_spending_plan(
                root_lead * sign, target, float(self._setting("max_loss")), float(self._setting("large_lead_max_loss"))
            )
        return enigma9_wave2_targets(infos, player, ENIGMA9_SHORTLIST, extra, cap)

    def _filter_challengers(self, scored, best_gtp):
        floor = float(self._setting("min_delta_e") or 0.0)
        cheap = float(self._setting("cheap_loss") or 0.0)
        abs_trap_e = ENIGMA_REPORT_ABS_TRAP_E if self._report_lowering_active() else 0.0
        kept, dropped = enigma9_delta_e_filter(scored, best_gtp, floor, cheap, abs_trap_e=abs_trap_e)
        best = next((c for c in scored if c["gtp"] == best_gtp), None)
        for c in dropped:
            self._log(
                f"DeltaE filter: dropped {c['gtp']} (dE={c['e'] - best['e']:+.2f} < {floor:.2f}, "
                f"vloss={c['loss']:.2f} > {cheap:.2f})"
            )
        if dropped:
            self._log(
                f"DeltaE filter: {len(scored)} -> {len(kept)} candidates (floor {floor:.2f}, cheap {cheap:.2f})"
            )
        return kept, dropped

    def _net_price(self):
        """接戦の損の重み（spec 2026-12-17-enigma-best-reduction-design.md）。1.0 = OFF。"""
        return float(self._setting("close_cost_weight"))

    def _near_margin(self):
        """点差の許容（spec 2026-12-17-enigma-best-reduction-design.md）。0 = OFF。"""
        return float(self._setting("near_margin") or 0.0)

    def _natural_loss(self, phase):
        """自然な手への差し替えで許す損（同 spec §7）。phase は opening / mid / yose。0 = OFF。"""
        return float(self._setting(f"{phase}_natural_loss") or 0.0)

    def _natural_min_hp(self):
        return float(self._setting("natural_min_hp") or 0.0)

    def _winning_natural(self):
        """勝勢の差し替え（同 spec §8）: (始めるリード, 許す損)。リード 0 = OFF。"""
        return float(self._setting("winning_natural_lead") or 0.0), float(self._setting("winning_natural_loss") or 0.0)


class EnigmaDeficitMixin(EnigmaPlusMixin):
    """難解＋のうち「序盤の劣勢」を持つ盤（13/19路）の共通部分。spec 2026-12-19-enigma-opening-deficit-design.md。

    劣勢でも罠と外しを続け（`TRAPS_WHEN_BEHIND`）、窓の中では 9段も打つ損な手をわざと選ぶ（`opening_deficit_*`・既定 OFF）。
    """

    TRAPS_WHEN_BEHIND = True
    DEFICIT_MAX_LOSS = ENIGMA_DEFICIT_MAX_LOSS  # わざと打つ損な手の 1 手の上限（目）
    DEFICIT_EXTEND_STOP = ENIGMA_DEFICIT_EXTEND_STOP    # 延長区間の stop / limit の上限（9路だけ小さい）
    DEFICIT_EXTEND_LIMIT = ENIGMA_DEFICIT_EXTEND_LIMIT
    SURPLUS_RESERVE = ENIGMA_REPORT_SURPLUS_RESERVE
    SURPLUS_LOW_RESERVE = ENIGMA_REPORT_SURPLUS_LOW_RESERVE  # 正確度が目標に届いていない間の確保ライン（第3世代 Task A）
    TRAP_KEEP = ENIGMA_REPORT_TRAP_KEEP  # 「罠を壊さない」条件の組（レポート引き下げ ON のとき・13路は緩める）
    DEFICIT_DEFAULTS = {
        "opening_deficit_until_move": 0,  # 窓（手数未満で発動・0=OFF）
        "opening_deficit_stop": 3.0,      # ここまで負けたら、わざと損をするのをやめる（目）
        "opening_deficit_limit": 5.0,     # 1 手打った後に許す最大の劣勢（正しく応じられた場合・目）
    }
    REPORT_DEFAULTS = {
        "target_accuracy": 0,                      # 終局レポート accuracy の目標値（0=OFF）
        "surplus_trap_max_loss": 0.0,              # 余剰リード時に許す自然な強い罠の最大損（目・0=OFF）
        "forced_hp_guard": ENIGMA9_NATURAL_FORCED_HP,  # 無条件で替えを見送る最善手 humanPolicy 上限（0.7=従来）
    }

    def _surplus_reserve(self):
        return self.SURPLUS_RESERVE

    def _effective_surplus_reserve(self, need_acc_drop=False, aim_jigo=False):
        """レポート引き下げ ON・正確度が目標に届いていない（need_acc_drop）・持碁狙いでない手番は低い確保ライン
        （13路 1.5 / 19路 2.5・spec 2026-12-21-enigma-plus-v3-competitive-lowering-design.md §4.2）、それ以外は従来の値。"""
        if self._report_lowering_active() and need_acc_drop and not aim_jigo:
            return self.SURPLUS_LOW_RESERVE
        return self._surplus_reserve()

    def _target_accuracy(self):
        return int(self._setting("target_accuracy") or 0)

    def _surplus_trap_max_loss(self):
        return float(self._setting("surplus_trap_max_loss") or 0.0)

    def _forced_hp_guard(self):
        return float(self._setting("forced_hp_guard") or ENIGMA9_NATURAL_FORCED_HP)

    def _report_lowering_active(self):
        return (
            self._target_accuracy() > 0
            or self._surplus_trap_max_loss() > 0
            or self._forced_hp_guard() > ENIGMA9_NATURAL_FORCED_HP + 1e-9
        )

    def _accuracy_state(self, player):
        """(need_acc_drop, live_rep)。束 OFF は (False, None)。

        need_acc_drop = target_accuracy > 0 なら「正確度の記録なし or 目標超」、そうでなく surplus_trap_max_loss > 0 なら True。
        同じ局面・同じ手番では 1 回だけ集計する（`_generate_move`・序盤の劣勢・劣勢演出の罠の延長が共有）。
        """
        if not self._report_lowering_active():
            return False, None
        cache = getattr(self, "_acc_state_cache", None)
        if cache is not None and cache[0] is self.cn and cache[1] == player:
            return cache[2]
        nodes = getattr(self.cn, "nodes_from_root", None)
        live_rep = enigma_live_report(nodes, player) if nodes is not None else None
        target_acc = self._target_accuracy()
        if target_acc > 0:
            need = live_rep is None or live_rep["accuracy"] > target_acc
        else:
            need = self._surplus_trap_max_loss() > 0
        self._acc_state_cache = (self.cn, player, (need, live_rep))
        return need, live_rep

    def _need_accuracy_drop(self, player):
        return self._accuracy_state(player)[0]

    def _window_extended(self, player, lead):
        """延長区間（設定の手数の後）でも序盤の劣勢・劣勢演出の罠の窓を開けるか（第3世代 Task B・spec §4.1(a)）。

        全部 AND: レポート引き下げ ON ／ 持碁狙いでない ／ ヨセ前（sticky フラグも手数 endgame_move も）／ リードが取れている ／
        正確度が目標に届いていない（`_need_accuracy_drop`）かリードが target_score を超えている。
        """
        if lead is None or not self._report_lowering_active() or bool(self._setting("aim_jigo")):
            return False
        if bool(getattr(self.game, f"_{self.KEY_PREFIX}_endgame", False)):
            return False
        if self.cn.depth >= int(self._setting("endgame_move")):
            return False
        return self._need_accuracy_drop(player) or lead > float(self._setting("target_score"))

    def _opening_deficit_move(self, player):
        """序盤の劣勢: 窓の中で、9段も打つ損な手を返す（無ければ None＝従来の選択のまま）。spec 2026-12-19-enigma-opening-deficit-design.md。

        9段 humanPolicy の高い順に ENIGMA_DEFICIT_PROBES 手を最善手と同じ深さの子局面で検証し、`enigma_deficit_pick` で選ぶ。
        勝率の下限（min_winrate）は見ない＝深さは `opening_deficit_stop` / `_limit` だけで決まる。最善手が 9段のほぼ必ず
        打つ手（`ENIGMA9_NATURAL_FORCED_HP` 以上）の手番は見送る。窓の外・OFF・リードが stop まで沈んだ手番は追加クエリ 0 本。
        調べた候補は `_deficit_entries` に残し、結局最善手を打つ手番の `_deficit_swap` が使う（追加クエリ 0 本）。
        レポート引き下げ ON は設定の手数の後も、`_window_extended` が真の間は続ける（延長区間・第3世代 Task B）。
        延長区間は stop を ENIGMA_DEFICIT_EXTEND_STOP、limit を ENIGMA_DEFICIT_EXTEND_LIMIT までに絞る。
        """
        self._deficit_entries = []
        depth = self.cn.depth
        until = int(self._setting("opening_deficit_until_move") or 0)
        if until <= 0 or depth < ENIGMA_DEFICIT_START:
            return None
        extended = depth >= until
        if extended and not self._report_lowering_active():
            return None
        root_lead = (self.cn.analysis.get("root") or {}).get("scoreLead")
        cands = self.cn.candidate_moves
        if root_lead is None or not cands or cands[0]["move"] == "pass":
            return None
        lead = root_lead * (1 if player == "B" else -1)
        stop = float(self._setting("opening_deficit_stop"))
        limit = float(self._setting("opening_deficit_limit"))
        if extended:
            if not self._window_extended(player, lead):
                return None
            stop = min(stop, self.DEFICIT_EXTEND_STOP)
            limit = min(limit, self.DEFICIT_EXTEND_LIMIT)
            self._log(f"Deficit: extended past move {until} (lead {lead:.2f}, stop {stop:.1f}, limit {limit:.1f})")
        if lead <= -stop:
            self._log(f"Deficit: hold (lead {lead:.2f})")
            return None
        best_gtp = cands[0]["move"]
        report_active = self._report_lowering_active()
        # レポート引き下げ ON: 同じ手番で取った親 humanSL があれば使う（後へ回した手番は罠の探索が取ったもの）。
        # getattr なのは `_generate_move` を通らない直接呼び出し（テスト）でも動くように
        stage_hp = getattr(self, "_turn_parent_hp", None) if report_active else None
        if not stage_hp or "humanPolicy" not in stage_hp:
            stage_hp = self._run_query(
                "Deficit hp",
                include_policy=True,
                ownership=False,
                visits=ENIGMA9_HP_CHILD_VISITS,
                extra_settings={"humanSLProfile": ENIGMA9_HUMAN_PROFILE, "ignorePreRootHistory": False},
            )
        if not stage_hp or "humanPolicy" not in stage_hp:
            self._log("Deficit: none (humanSL unavailable)")
            return None
        size = self.game.board_size
        hp_of = enigma9_hp_lookup(stage_hp["humanPolicy"], size)
        if hp_of(best_gtp) >= self._forced_hp_guard():
            self._log(f"Deficit: none ({best_gtp} is a near-forced 9d move, hp={hp_of(best_gtp):.0%})")
            return None
        points = (Move((x, y), player=player).gtp() for x in range(size[0]) for y in range(size[1]))
        # レポート引き下げ ON は `enigma_deficit_pick(hard_mode=True)` の下限で読む（第3世代 Task B）: 最善手が半強制帯（70% 以上）なら
        # 3%、9段の本命（ENIGMA_DEFICIT_CLEAR_HP 以上）なら 4%、それ以外は難しい手の下限 2.5%。必ず外す手は読まない
        min_hp = ENIGMA_DEFICIT_HARD_MIN_HP
        if report_active:
            best_hp = hp_of(best_gtp)
            if best_hp >= ENIGMA9_NATURAL_FORCED_HP - 1e-9:
                min_hp = ENIGMA_REPORT_SEMI_FORCED_MIN_HP
            elif best_hp >= ENIGMA_DEFICIT_CLEAR_HP - 1e-9:
                min_hp = ENIGMA_DEFICIT_REPORT_CLEAR_MIN_HP
            else:
                min_hp = ENIGMA_DEFICIT_REPORT_HARD_MIN_HP
        natural = [g for g in points if g != best_gtp and hp_of(g) >= min_hp]
        natural = sorted(natural, key=lambda g: -hp_of(g))[:ENIGMA_DEFICIT_PROBES]
        if not natural:
            self._log(f"Deficit: none (no other 9d move, {best_gtp} hp={hp_of(best_gtp):.0%})")
            return None
        if report_active:
            # 同じ手番で読んだ子局面は読み直さない（後へ回した手番は罠の探索が読んだ手を含む）
            probes = getattr(self, "_turn_probe_cache", None)
            if probes is None:
                probes = {}
                setattr(self, "_turn_probe_cache", probes)
            missing = [g for g in [best_gtp] + natural if g not in probes]
            if missing:
                new_probes, _ = self._probe_children(missing, player)
                probes.update(new_probes)
            setattr(self, "_turn_parent_hp", stage_hp)
        else:
            probes, _ = self._probe_children([best_gtp] + natural, player)
            # 差し替え（`_deficit_swap`）の先読みが同じ手番の子局面を使う。束 OFF の選択はこのキャッシュを読まない
            cache = getattr(self, "_turn_probe_cache", None)
            if cache is None:
                cache = {}
                setattr(self, "_turn_probe_cache", cache)
            cache.update(probes)
        opponent = "W" if player == "B" else "B"
        entries, best_lead = [], None
        for gtp in [best_gtp] + natural:
            probe = probes.get(gtp) or {}
            lead_after, _wr = enigma9_verified_metrics(probe.get("clean"), player)
            human = (probe.get("hp") or {}).get("humanPolicy")
            if lead_after is None or not human:
                if gtp == best_gtp:
                    self._log("Deficit: none (best-move probe unavailable)")
                    return None
                continue
            if gtp == best_gtp:
                best_lead = lead_after
            replies, _b = enigma9_reply_table(probe["clean"]["moveInfos"], opponent)
            reply_hp = enigma9_hp_lookup(human, size)
            e, _cov = enigma9_expected_punish(replies, reply_hp)
            entry = {
                "gtp": gtp, "loss": best_lead - lead_after, "lead": lead_after, "own_hp": hp_of(gtp),
                "e": e, "find": enigma9_reply_findability(replies, reply_hp),
            }
            if report_active:
                entry["wr_after"] = _wr
            entries.append(entry)
        self._deficit_entries = entries
        semi_forced = report_active and entries[0]["own_hp"] >= ENIGMA9_NATURAL_FORCED_HP - 1e-9
        pick, guarded = enigma_deficit_pick(
            entries, best_gtp, limit, self.DEFICIT_MAX_LOSS,
            semi_forced=semi_forced, hard_mode=report_active,
        )
        if guarded:
            self._log(
                f"Deficit: guard dropped {[(c['gtp'], round(c['own_hp'], 3)) for c in guarded]} "
                f"({best_gtp} hp={entries[0]['own_hp']:.0%})"
            )
        if pick is None:
            self._log(
                f"Deficit: none (lead {lead:.2f}, natural {len(entries) - 1}, best E={entries[0]['e']:.2f} "
                f"hp={entries[0]['own_hp']:.3f})"
            )
            return None
        kind = "natural" if pick["own_hp"] >= (ENIGMA_DEFICIT_REPORT_MIN_HP if report_active else ENIGMA_DEFICIT_MIN_HP) else "hard"
        self._log(
            f"Deficit: played {pick['gtp']} ({kind}, lead {lead:.2f} -> {pick['lead']:.2f}, vloss={pick['loss']:.2f}, "
            f"E={pick['e']:.2f}, find_hp={pick['find']:.3f}, own_hp={pick['own_hp']:.3f}) instead of {best_gtp} "
            f"(hp {entries[0]['own_hp']:.3f}, E={entries[0]['e']:.2f})"
        )
        self.ring_decision = {"kind": "deficit", "trap": False}
        if not self._opening_fast():  # 序盤を速く打つ窓は補充の空き時間を潰さない
            self._start_ponder(pick["gtp"], probes.get(pick["gtp"]), player)
        return (
            Move.from_gtp(pick["gtp"], player=player),
            f"{self.LABEL}: opening deficit move {pick['gtp']} (verified loss {pick['loss']:.2f}, lead "
            f"{lead:.2f} -> {pick['lead']:.2f} if answered correctly, 9d policy {pick['own_hp']:.1%}) instead of {best_gtp}.",
        )

    def _defer_opening_deficit_for_underdog(self, player):
        """序盤の劣勢を劣勢演出の罠の後へ回す手番か（第2世代 Task 3・spec 2026-12-21-enigma-plus-v2-core-logic-design.md 改修2）。

        全部 AND: レポート引き下げ ON ／ 序盤の劣勢の窓の中（ENIGMA_DEFICIT_START <= 手数 < opening_deficit_until_move。
        それ以降は `_window_extended` が真の延長区間で、stop を ENIGMA_DEFICIT_EXTEND_STOP に絞る・第3世代 Task B）／
        9段委譲の窓の外 ／ ヨセ前（sticky フラグも手数も）／ 持碁狙い（aim_jigo）でない ／ リードが opening_deficit_stop より上 ／
        劣勢演出の罠の窓（`enigma9_underdog_window`・cap は消費モードの計画 `enigma9_spending_plan`）が開いている。
        どれかが欠ければ False＝従来どおり序盤の劣勢を先に試す（窓が閉じた手番に罠のプローブを増やさない）。
        True の手番は `_generate_move` が劣勢演出の罠を先に探し、打たなかったときに `_opening_deficit_move` を呼ぶ。
        """
        if not self._report_lowering_active():
            return False
        depth = self.cn.depth
        until = int(self._setting("opening_deficit_until_move") or 0)
        if until <= 0 or depth < ENIGMA_DEFICIT_START:
            return False
        if enigma9_opening_handoff(depth, self._setting("opening_humanstyle_moves")):
            return False
        if bool(getattr(self.game, f"_{self.KEY_PREFIX}_endgame", False)) or depth >= int(self._setting("endgame_move")):
            return False
        if bool(self._setting("aim_jigo")):
            return False  # 持碁狙いは cap と target を変えて早く返ることがある＝後へ回すと序盤の劣勢が試されない
        root_lead = (self.cn.analysis.get("root") or {}).get("scoreLead")
        cands = self.cn.candidate_moves
        if root_lead is None or not cands or cands[0]["move"] == "pass":
            return False
        lead = root_lead * (1 if player == "B" else -1)
        extended = self._window_extended(player, lead)
        stop = float(self._setting("opening_deficit_stop"))
        if depth >= until:
            # 延長区間（第3世代 Task B）: `_opening_deficit_move` と同じ条件・同じ絞った stop
            if not extended:
                return False
            stop = min(stop, self.DEFICIT_EXTEND_STOP)
        if lead <= -stop:
            return False
        target = float(self._setting("target_score"))
        large_cap = float(self._setting("large_lead_max_loss"))
        cap, _cw, _budget = enigma9_spending_plan(lead, target, float(self._setting("max_loss")), large_cap)
        under_until = int(self._setting("underdog_until_move") or 0)
        if 0 < under_until <= depth and extended:
            under_until = depth + 1  # `_generate_move` の劣勢演出の罠と同じ延長
        win = enigma9_underdog_window(
            depth, under_until, self._setting("underdog_deficit"), False, lead, cap,
            large_cap, min(target, ENIGMA9_UNDERDOG_UPPER),
        )
        return win is not None

    def _deficit_swap(self, best_gtp, player):
        """最善手の差し替え: 受けにくさを落とさずに替えられる自然な手を返す（無ければ None＝最善手のまま）。

        候補は同じ手番の `_opening_deficit_move` が子局面で検証したもの＝窓の中だけで働き、追加クエリは 0 本。
        """
        entries = self._deficit_entries
        pick = enigma_deficit_swap_pick(entries, best_gtp, self.DEFICIT_MAX_LOSS)
        if pick is None:
            return None
        best = next(c for c in entries if c["gtp"] == best_gtp)
        self._log(
            f"Deficit swap: played {pick['gtp']} (lead {best['lead']:.2f} -> {pick['lead']:.2f}, vloss={pick['loss']:.2f}, "
            f"E={pick['e']:.2f} vs best {best['e']:.2f}, find_hp={pick['find']:.3f} vs {best['find']:.3f}, "
            f"own_hp={pick['own_hp']:.3f} vs {best['own_hp']:.3f}) instead of {best_gtp}"
        )
        delta_e = pick["e"] - best["e"]
        self.ring_decision = {
            "kind": "natural", "phase": "deficit swap", "delta_e": delta_e,
            "trap": self._ring_trap(delta_e, pick["e"], pick["find"]),
        }
        if not self._opening_fast():  # 序盤を速く打つ窓は補充の空き時間を潰さない
            cache = getattr(self, "_turn_probe_cache", None) or {}
            self._start_ponder(pick["gtp"], cache.get(pick["gtp"]), player)
        return (
            Move.from_gtp(pick["gtp"], player=player),
            f"{self.LABEL}: equally hard natural move {pick['gtp']} (verified loss {pick['loss']:.2f}, expected punish {pick['e']:.2f} vs "
            f"best {best['e']:.2f}, 9d policy {pick['own_hp']:.1%}) instead of {best_gtp}.",
        )


@register_strategy(AI_ENIGMA_9_PLUS)
class Enigma9PlusStrategy(EnigmaDeficitMixin, Enigma9Strategy):
    """9路専用「難解＋」＝難解（9路）＋ `EnigmaPlusMixin`（罠探索の拡張・ΔE 床）。既定値は 13路の実測から
    置いたものを流用（spec 追記12-3）。sticky ヨセフラグは `game._enigma9plus_endgame`。

    2026-12-22 に `EnigmaDeficitMixin`（序盤の劣勢・終局レポート引き下げ）を足した。13/19路と違う点:
    - 劣勢でも罠を続けるのは、新しい機能（`opening_deficit_*`・`target_accuracy`・`surplus_trap_max_loss`・
      `forced_hp_guard`）のどれかが ON のときだけ（`_traps_when_behind`）＝全部 OFF なら従来とビット同一
    - 目数の定数は 9路用（2 目の劣勢で勝率が約 10% まで落ちる）
    - 序盤（`ENIGMA_REPORT_OWN_RARE_UNTIL_9` 手まで）は従来の net のまま＝珍しい手への加点（研究外し）を残す
    """

    KEY_PREFIX = "enigma9plus"
    LABEL = "Enigma9Plus"
    TRAPS_WHEN_BEHIND = False
    PONDER_EXTRA_WAVE2 = ENIGMA9_PONDER_REPLIES - ENIGMA9_PONDER_WAVE2  # 先読みの応手 5 手すべての子局面まで温める
    DEFICIT_MAX_LOSS = ENIGMA_DEFICIT_MAX_LOSS_9
    DEFICIT_EXTEND_STOP = ENIGMA_DEFICIT_EXTEND_STOP_9
    DEFICIT_EXTEND_LIMIT = ENIGMA_DEFICIT_EXTEND_LIMIT_9
    SURPLUS_RESERVE = ENIGMA_REPORT_SURPLUS_RESERVE_9
    SURPLUS_LOW_RESERVE = ENIGMA_REPORT_SURPLUS_LOW_RESERVE_9
    TRAP_KEEP = ENIGMA_REPORT_TRAP_KEEP_9
    DEFICIT_DEFAULTS = {
        **EnigmaDeficitMixin.DEFICIT_DEFAULTS,
        "opening_deficit_stop": 1.0,
        "opening_deficit_limit": 2.0,
    }
    SETTING_DEFAULTS = {
        **Enigma9Strategy.SETTING_DEFAULTS,
        **EnigmaPlusMixin.PLUS_DEFAULTS,
        **DEFICIT_DEFAULTS,
        **EnigmaDeficitMixin.REPORT_DEFAULTS,
    }

    def _traps_when_behind(self):
        return self._report_lowering_active() or int(self._setting("opening_deficit_until_move") or 0) > 0

    def _report_keeps_own_rare(self):
        return self.cn.depth < ENIGMA_REPORT_OWN_RARE_UNTIL_9

    def _behind_cap(self, lead, cap, in_yose=False):
        if lead is None or lead >= 0 or not self._report_lowering_active():
            return cap
        return min(cap, ENIGMA_REPORT_BEHIND_MAX_LOSS_9)

    def _yose_rule(self):
        return (ENIGMA_REPORT_UNSETTLED_ABS_9, False) if self._report_lowering_active() else super()._yose_rule()

    def _last_resort_rule(self):
        return ENIGMA_REPORT_LAST_RESORT_9 if self._report_lowering_active() else None

    def _generate_move(self):
        self._turn_probe_seed = None
        # 先読みは打つ手が決まってから始める。選んだ時点で始めると、読み直し（1000 visits）が先読みの 2500 visits と
        # GPU を取り合って 3 倍ほど延び、選び直したときは捨てる手の応手を読むことになる
        self._hold_ponder, self._held_ponder = True, None
        try:
            result = super()._generate_move()
            if self._report_lowering_active():
                result = self._confirmed_generate_move(result)
        finally:
            self._turn_probe_seed = None
            self._hold_ponder = False
        self._start_turn_ponder(result[0])
        return result

    def _start_turn_ponder(self, move):
        """打つ手 move の先読みを始める。子局面を読まずに決めた手番は、自ノードの解析の後に始める形にする。"""
        held, self._held_ponder = self._held_ponder, None
        if move.is_pass:
            return
        gtp = move.gtp()
        # 子局面を読んでいない手でも、選択の側は probe=None で先読みを頼んでくることがある＝頼まれたかどうかでは決めない
        probe = held[1] if held is not None and held[0] == gtp else None
        probe = probe or (getattr(self, "_turn_probe_cache", None) or {}).get(gtp)
        probed = bool(((probe or {}).get("hp") or {}).get("humanPolicy"))
        self._start_ponder(gtp, probe if probed else None, self.cn.next_player, own_first=not probed)

    def _confirmed_generate_move(self, result):
        """選んだ手の子局面を深く読み直し、損を小さく見積もっていたら読み直した値で選び直す。

        対象は子局面の検証で選んだ最善手以外の手だけ（最善手・9段に任せた手・終局の手はそのまま）。
        読み直しに失敗したら選んだ手をそのまま返す。
        """
        player = self.cn.next_player
        candidates = self.cn.candidate_moves
        best_gtp = candidates[0]["move"] if candidates else None
        confirmed = set()
        for _ in range(ENIGMA_REPORT_CONFIRM_ROUNDS_9):
            move = result[0]
            gtp = move.gtp()
            probe = self._turn_probe_cache.get(gtp)
            shallow, _wr = enigma9_verified_metrics((probe or {}).get("clean"), player)
            if move.is_pass or gtp == best_gtp or gtp in confirmed or shallow is None:
                return result
            deep = self._run_query(
                f"confirm {gtp}",
                next_move=Move.from_gtp(gtp, player=player),
                include_policy=False,
                visits=ENIGMA_REPORT_CONFIRM_VISITS_9,
                extra_settings={"ignorePreRootHistory": False},
            )
            lead, _wr = enigma9_verified_metrics(deep, player)
            if lead is None:
                self._log(f"Confirm {gtp}: unavailable -> keep it")
                return result
            confirmed.add(gtp)
            if shallow - lead < ENIGMA_REPORT_CONFIRM_DROP_9:
                self._log(f"Confirm {gtp}: lead {shallow:+.2f} -> {lead:+.2f}, keep it")
                return result
            self._log(f"Confirm {gtp}: lead {shallow:+.2f} -> {lead:+.2f}, choosing again")
            self._turn_probe_seed = {**self._turn_probe_cache, gtp: {**probe, "clean": deep}}
            result = super()._generate_move()
        return result


@register_strategy(AI_ENIGMA_13_PLUS)
class Enigma13PlusStrategy(EnigmaDeficitMixin, Enigma13Strategy):
    """13路専用「難解＋」＝難解（13路）＋ `EnigmaPlusMixin`（罠探索の拡張・ΔE 床）。設計と実測は spec 追記12〜12-3。
    `EnigmaDeficitMixin`（序盤の劣勢・劣勢でも罠を続ける）は 2026-12-20 に追加。sticky ヨセフラグは `game._enigma13plus_endgame`。"""

    KEY_PREFIX = "enigma13plus"
    LABEL = "Enigma13Plus"
    DEFICIT_MAX_LOSS = ENIGMA_DEFICIT_MAX_LOSS_13
    SURPLUS_RESERVE = ENIGMA_REPORT_SURPLUS_RESERVE_13
    SURPLUS_LOW_RESERVE = ENIGMA_REPORT_SURPLUS_LOW_RESERVE_13
    TRAP_KEEP = ENIGMA_REPORT_TRAP_KEEP_13  # 13路は要求 E に天井（<= 1.25）・受けやすい手の禁止は維持（2026-12-21）
    SETTING_DEFAULTS = {
        **Enigma13Strategy.SETTING_DEFAULTS,
        **EnigmaPlusMixin.PLUS_DEFAULTS,
        **EnigmaDeficitMixin.DEFICIT_DEFAULTS,
        **EnigmaDeficitMixin.REPORT_DEFAULTS,
        "yose_behind_max_loss": 0.0,  # 負けているヨセで外す手へ払ってよい損の上限（目・0=OFF）。spec 2026-12-23-enigma13-target-2850-design.md
    }

    def _behind_cap(self, lead, cap, in_yose=False):
        """負けているヨセ（リード 0 目未満）だけ、外す手の損の上限を `yose_behind_max_loss` に絞る。

        強い人はヨセでほとんど損をしない（2700 以上の 100 手目以降・8 目差以内で 1 手 0.09 目）ので、負けているヨセの損な手は
        不自然に見える。0.3〜0.5 目なら同じ価値の手への外しは残り、最善手だけにはならない。
        """
        limit = float(self._setting("yose_behind_max_loss") or 0.0)
        if not in_yose or lead is None or lead >= 0 or limit <= 0 or cap <= limit:
            return cap
        self._log(f"Behind cap: lead={lead:.2f} cap {cap:.2f} -> {limit:.2f}")
        return limit


@register_strategy(AI_ENIGMA_19)
class Enigma19Strategy(Enigma9Strategy):
    """19路専用「難解」戦略(Enigma9Strategy の盤サイズ・設定キー・既定値差し替え版)。

    選択パイプライン(二段の漏斗 → 子局面プローブの同深さ検証 → net 比較)・
    勝勢時の消費モード・ヨセの余剰予算・フェイルセーフはすべて 9/13 路版と共通。
    差分は既定値だけ:

    - max_loss 2.0(GUI 候補値の天井 4.0): 悪手フィルタは 13 路と同じ NORMAL=5.6 だが、
      19 路は盤が広く対局も長い(〜250手)ぶん1手の損失の挽回機会が多いので、
      13 路(1.5/天井3.0)から一段だけ広げる。5.6(悪手フィルタ)までは開けない=
      「難解だが悪手ではない」帯に留める
    - large_lead_max_loss 8.0: jigo の 13/19 路既定(`jigo_large_lead_max_loss`)と同値
    - endgame_move 150 / unsettled_max 36: 19 路の対局長へのスケール。150 は
      jigo の 19 路ヨセ委譲既定(`jigo_endgame_move`)・deception phase3 開始と同じ
      手数で、盤点数比(361 ≒ 13路の 2.1 倍)とも整合する。未確定点は
      ≒ 361 点の 10%。ヨセ判定は手数 AND 未確定点なので、手数側が早めでも
      未確定点条件が早すぎる切替を防ぐのは 9/13 路と同じ
    """

    BOARD_LEN = 19
    KEY_PREFIX = "enigma19"
    LABEL = "Enigma19"
    SETTING_DEFAULTS = {
        "max_loss": 2.0,
        "large_lead_max_loss": 8.0,
        "min_winrate": 0.3,
        "net_margin": 0.0,
        "endgame_move": 150,
        "unsettled_max": 36,
        "target_score": 2.0,
        "aim_jigo": False,
        "opening_humanstyle_moves": 20,   # 序盤 N 手を HumanStyle 9段で打つ（0=OFF）
        "locality_stddev": ENIGMA9_LOCALITY_STDDEV,   # 局所性 σ（0=OFF）。spec 2026-08-25-enigma-locality-design.md
        "locality_slack": ENIGMA9_LOCALITY_SLACK,    # 同点帯の幅（目相当）
        "gamble_until_move": 0,          # 序盤の賭け罠の窓（手数未満で発動・0=OFF）。spec 2026-09-17-enigma-gamble-design.md
        "gamble_min_winrate": 0.35,      # 賭け罠: 正しく応じられた場合の勝率の下限
        "gamble_min_delta_e": 0.5,       # 賭け罠: 罠とみなす E の上積み（目）
        "overdraft_deficit": 0.0,            # 捨て身の罠: 最大ビハインド（目・0=OFF）。spec 2026-09-18-enigma-overdraft-design.md
        "overdraft_answered_max": 0.0,       # 捨て身の罠: 応じられた後のリードの上限（0=必ずマイナス・99=目標差未満）
        "overdraft_min_fooled_lead": 2.0,    # 捨て身の罠: 引っかかった場合に残るリードの下限（目）
        "overdraft_probes": 6,               # 捨て身の罠: 追加プローブ数
        "underdog_until_move": 0,            # 劣勢演出の罠の窓（手数未満で発動・0=OFF）。spec 2026-11-17-enigma-underdog-design.md
        "underdog_deficit": 2.0,             # 劣勢演出の罠: 応じられた場合の最大ビハインド（目）
        "underdog_probes": 6,                # 劣勢演出の罠: 追加プローブ数
        "min_own_hp": 0.0,                   # 自然さの床: 外す先に要る 9段 humanPolicy の下限（0=OFF）。spec 2026-12-17-enigma-natural-floor-design.md
    }


@register_strategy(AI_ENIGMA_19_PLUS)
class Enigma19PlusStrategy(EnigmaDeficitMixin, Enigma19Strategy):
    """19路専用「難解＋」＝難解（19路）＋ `EnigmaPlusMixin`（罠探索の拡張・ΔE 床）。既定値は 13路の実測から
    置いたものを流用（19路は監視対局のログが無く未計測。候補プールが最も大きい盤なので安い順 7 手の偏りは
    最も強いはず＝spec 追記12-3）。sticky ヨセフラグは `game._enigma19plus_endgame`。"""

    KEY_PREFIX = "enigma19plus"
    LABEL = "Enigma19Plus"
    TRAP_KEEP = ENIGMA_REPORT_TRAP_KEEP_19  # 19路は要求 E に天井（<= 1.8）・受けやすい手の禁止（2026-12-21）
    SETTING_DEFAULTS = {
        **Enigma19Strategy.SETTING_DEFAULTS,
        **EnigmaPlusMixin.PLUS_DEFAULTS,
        **EnigmaDeficitMixin.DEFICIT_DEFAULTS,
        **EnigmaDeficitMixin.REPORT_DEFAULTS,
        "opening_fast_moves": 0,  # 最初の N 手を少ない探索で速く打つ（0=OFF）。spec 2026-12-20-enigma-opening-fast-design.md
    }

    def _opening_fast(self):
        fast_moves = self._setting("opening_fast_moves")
        return bool(fast_moves) and opening_fast_window(
            fast_moves, self._setting("opening_humanstyle_moves"), self.game.board_size, self.cn.depth,
            len(self.cn.root.placements),
        )


# ===== 「擬態」戦略 ai:mimic13（13路）の純関数群 =====
# 設計: docs/superpowers/specs/2026-09-17-mimic13-strategy-design.md
#
# 目的は「相手より低い AI 最善手一致率を保ったまま勝つ」。不一致1回の値段を
#   price(c) = max(0, vloss(c)) - (E(c) - E(best))
# （検証済み損失 − 相手の期待損失の上積み。難解の net から rarity 項を外したものと同値）で測り、
# リード連動の支払い上限 λ（mimic_price_cap）の内側で、人間らしい手（humanPolicy）か罠（ΔE）の
# 資格を持つ最安の手へ外す。プローブ条件・E の定義は難解（ENIGMA9_* / enigma9_*）を共有する。

MIMIC_BEHIND_LIMIT = -1.0      # lead がこれ未満なら λ=0（期待値プラスの手だけ）。13路 komi 込みの黒の開始時 lead は僅かに負なので 0 にしない
MIMIC_TRAP_MIN_HP = 0.005      # 罠でも要求する humanPolicy 下限（NN 下限に張り付いた手を除く・jigo の MIN_HP_HARD_FLOOR と同値）
MIMIC_SHORTLIST_NATURAL = 4    # 子局面プローブに回す「自然な候補」（hp 降順）
MIMIC_SHORTLIST_CHEAP = 4      # 同「安い順」（これに probe_extra 手の spread が足される）


def mimic_price_cap(lead, reserve, spend_rate, free_loss, max_loss, behind_limit=MIMIC_BEHIND_LIMIT):
    """不一致1回に払ってよい price の上限 λ（目）。lead が取れなければ None（呼び出し側は最善手）。

    lead は打つ側視点の目差。surplus = lead - reserve が「ヨセを 9段に任せても勝ち切るための
    確保リード」を超えた余剰で、1手に払うのはその spend_rate 倍まで（天井 max_loss）。余剰が無くても
    free_loss（タダ同然）までは払う。lead < behind_limit では 0＝price <= 0（期待値プラスの罠）しか通らない。
    """
    if lead is None:
        return None
    if lead < behind_limit:
        return 0.0
    surplus = lead - reserve
    if surplus <= 0:
        return min(free_loss, max_loss)
    return min(max_loss, max(free_loss, surplus * spend_rate))


def mimic_hp_top(human_policy, board_size):
    """盤上全点の humanPolicy 最大値（pass 除く・非合法点の -1 は 0 扱い）。"""
    bx, by = board_size
    return max([0.0] + [v for v in human_policy[: bx * by] if v is not None])


def mimic_natural_floor(hp_top, min_hp, ratio):
    """「人間らしい外し」に要求する humanPolicy 下限＝絶対値 min_hp と第一感トップ比 ratio の大きいほう。

    第一感が1点に集中した局面（hp_top 0.9）では相対側 0.18 が効いて代替手が消え、分散した局面
    （hp_top 0.1）では絶対側が効く＝「有力候補が1つしかないのに外す」を構造的に防ぐ。
    """
    return max(min_hp, ratio * max(0.0, hp_top))


def mimic_shortlist(pool, hp_of, floor, k_natural=MIMIC_SHORTLIST_NATURAL, k_cheap=MIMIC_SHORTLIST_CHEAP, extra=0):
    """子局面プローブに回す挑戦者: 自然な候補を hp 降順に k_natural 手 ＋ 残りから安い順 k_cheap 手 ＋ spread extra 手。

    難解の shortlist は「安い順」だけなので、9段の第一感だが 1 目前後損な手が漏れる。擬態の主役は
    その手なので hp 上位を先に確保し、残り枠は難解＋と同じ規則（`enigma9_shortlist_spread`）で罠を探す。
    pool は `enigma9_admissible` の出力（{"gtp","loss","visits","wr"}）。
    """
    naturals = sorted(
        [c for c in pool if hp_of(c["gtp"]) >= floor],
        key=lambda c: (-hp_of(c["gtp"]), c["loss"]),
    )[: max(0, int(k_natural))]
    taken = {c["gtp"] for c in naturals}
    rest = [c for c in pool if c["gtp"] not in taken]
    return naturals + enigma9_shortlist_spread(rest, int(k_cheap), int(extra))


def mimic_qualifies(hp, delta_e, floor, trap_min_delta_e, trap_min_hp=MIMIC_TRAP_MIN_HP):
    """外し候補の資格: "natural"（人間らしい）/ "trap"（相手を騙す手＝人間らしさ免除）/ None。"""
    if hp >= floor:
        return "natural"
    if delta_e >= trap_min_delta_e and hp >= trap_min_hp:
        return "trap"
    return None


def mimic_choose(scored, best_gtp, lam, slack):
    """資格あり・price <= λ の非最善手から price 最小を選ぶ。最小から slack 以内の帯は humanPolicy 最大。

    scored: [{"gtp","price","own_hp","kind", ...}]。該当なしは None（呼び出し側は最善手）。
    帯の全員が price <= λ を満たす（帯は eligible の部分集合）ので、人間らしさのために λ を超えて払うことはない。
    """
    eligible = [c for c in scored if c["gtp"] != best_gtp and c.get("kind") and c["price"] <= lam]
    if not eligible:
        return None
    cheapest = min(c["price"] for c in eligible)
    band = [c for c in eligible if c["price"] <= cheapest + slack]
    return max(band, key=lambda c: (c["own_hp"], -c["price"]))


def mimic_yose_delegates(lead, reserve):
    """ヨセを HumanStyle 9段へ任せてよいか（確保リードを持っている手番だけ。未満は最善手で勝ちを守る）。"""
    return lead is not None and lead >= reserve


@register_strategy(AI_MIMIC_13)
class Mimic13Strategy(Enigma13Strategy):
    """13路専用「擬態」戦略＝相手より低い AI 最善手一致率を保ったまま勝つ。

    序盤〜中盤は、リード連動の支払い上限 λ（`mimic_price_cap`）の内側で、不一致1回の値段
    price = max(0, vloss) − (E − E_best) が最も安い「資格のある」非最善手へ外す。資格は
    人間らしさ（humanSL 9段の humanPolicy が床以上）か罠（ΔE が trap_min_delta_e 以上＝相手を騙す手は
    人間らしさを免除）。最善手の humanPolicy が dominant_hp 以上の手番は外さない（外すとバレる）。
    price が負の手＝期待値プラスの罠は余剰が無くても打てるので、相手の悪手を誘って予算を作る。
    ヨセ（手数 AND 未確定点・sticky）は HumanStyle 9段へ委譲し、lead < reserve の手番だけ最善手。

    難解（Enigma13Strategy）のヘルパー（子局面プローブ・先読み・終局帯）を再利用し、選択フローだけ
    上書きする。すべての分岐は「KataGo 最善手を打つ」に倒れる。
    設計: docs/superpowers/specs/2026-09-17-mimic13-strategy-design.md
    """

    BOARD_LEN = 13
    KEY_PREFIX = "mimic13"
    LABEL = "Mimic13"
    SETTING_DEFAULTS = {
        "max_loss": 2.0,            # 1手の損失上限（検証済み・目）＝λ の天井
        "reserve": 3.0,             # 確保するリード（目）。余剰 = lead − これ。ヨセの 9段委譲の条件にも使う
        "spend_rate": 0.25,         # 1手で余剰の何割まで払うか
        "free_loss": 0.3,           # 余剰が無くても払う「タダ同然」の price（目）
        "min_winrate": 0.4,         # 着手後勝率フロア（打つ側視点）
        "dominant_hp": 0.8,         # 最善手の humanPolicy がこれ以上なら外さない
        "min_human_policy": 0.05,   # 自然な外しの humanPolicy 下限（絶対値）
        "natural_ratio": 0.2,       # 同（第一感トップ比）
        "trap_min_delta_e": 0.5,    # 罠とみなす E の上積み（目）。99 で罠の免除なし
        "cost_slack": 0.3,          # price の同値帯（帯の中は humanPolicy 最大）
        "probe_extra": 4,           # 罠探索で高い帯から足すプローブ数
        "endgame_move": 85,         # ヨセ切替手数（HumanStyle 自身の終局閾値 ceil(0.5×169) と同じ）
        "unsettled_max": 16,        # ヨセ判定の未確定点上限
    }

    def _log_rates(self, player):
        """自分と相手の AI 最善手一致率をログに出す（判定には使わない。ログ失敗で着手を止めない）。"""
        try:
            nodes = [n for n in self.cn.nodes_from_root if n.move and not n.is_root]
            mine, opp, counted = parity9_match_tally(nodes, player)
        except Exception:
            return
        if counted:
            self._log(
                f"Rate: mine={mine}/{counted} ({mine / counted:.0%}) opp={opp}/{counted} ({opp / counted:.0%})"
            )

    def _expected_punish_of(self, probe, opponent):
        """子局面プローブ（clean + hp）から E（相手の期待損失）を返す。不完全なら None。"""
        clean, hp_child = (probe or {}).get("clean"), (probe or {}).get("hp")
        if not clean or not clean.get("moveInfos") or not hp_child or "humanPolicy" not in hp_child:
            return None
        replies, _best_reply = enigma9_reply_table(clean["moveInfos"], opponent)
        if not replies:
            return None
        e_punish, _coverage = enigma9_expected_punish(
            replies, enigma9_hp_lookup(hp_child["humanPolicy"], self.game.board_size)
        )
        return e_punish

    def _yose_move(self, lead, reserve):
        if not mimic_yose_delegates(lead, reserve):
            self._log(f"Yose: lead {lead:.2f} < reserve {reserve:.1f} -> best move")
            return self._best_move(
                f"{self.LABEL}: endgame, securing the win (lead {lead:.2f} < reserve {reserve:.1f}), playing best move."
            )
        self._log(f"Yose: lead {lead:.2f} >= reserve {reserve:.1f} -> HumanStyle rank_9d")
        delegate = HumanStyleStrategy(self.game, {"human_kyu_rank": -8, "modern_style": True})
        move, thoughts = delegate.generate_move()
        return move, f"[{self.LABEL}→9d yose] {thoughts}"

    def _generate_move(self) -> Tuple[Move, str]:
        self._cancel_ponder()  # 前手番の先読みの残骸を最初に打ち切る
        self.wait_for_analysis()
        player = self.cn.next_player
        sign = 1 if player == "B" else -1
        opponent = "W" if player == "B" else "B"

        side = self.BOARD_LEN
        if max(self.game.board_size) != side:
            self.game.katrain.log(
                f"[{type(self).__name__}] board size {self.game.board_size} is not {side}x{side}; "
                f"this mode is {side}x{side}-only, playing KataGo best move",
                OUTPUT_INFO,
            )
            return self._best_move(f"{self.LABEL}: not a {side}x{side} board, playing best move.")

        cands = self.cn.candidate_moves
        if not cands:
            return self._best_move(f"{self.LABEL}: no candidate moves.")
        best_gtp = cands[0]["move"]
        if best_gtp == "pass":
            return self._best_move(f"{self.LABEL}: best move is pass, playing it.")

        terminal = self._terminal_band_move(cands, player)
        if terminal is not None:
            return terminal

        root_lead = (self.cn.analysis.get("root") or {}).get("scoreLead")
        if root_lead is None:
            self._log("Lead unavailable -> best move")
            return self._best_move(f"{self.LABEL}: lead unavailable, playing best move.")
        lead = root_lead * sign
        reserve = float(self._setting("reserve"))

        # ---- ヨセ（手数 AND 未確定点・sticky）→ HumanStyle 9段へ委譲 ----
        # 突入の判定にだけ ownership Probe を撃つ（sticky 後は追加クエリなし）。ownership が取れなければ
        # `parity9_is_endgame` が手数だけでヨセ入りに倒す＝「測れない＝外し続ける」にならない
        endgame_flag = f"_{self.KEY_PREFIX}_endgame"
        in_yose = bool(getattr(self.game, endgame_flag, False))
        endgame_move = int(self._setting("endgame_move"))
        if not in_yose and self.cn.depth >= endgame_move:
            unsettled_max = int(self._setting("unsettled_max"))
            probe = self._run_query(
                "Probe",
                include_policy=False,
                ownership=True,
                extra_settings={"ignorePreRootHistory": False, "wideRootNoise": 0.0},
            )
            ownership = probe.get("ownership") if probe else None
            n_unsettled = (
                None if ownership is None else sum(1 for o in ownership if abs(o) < PARITY9_UNSETTLED_ABS)
            )
            if parity9_is_endgame(self.cn.depth, ownership, endgame_move, unsettled_max):
                setattr(self.game, endgame_flag, True)  # sticky
                in_yose = True
            self._log(
                f"Endgame check: depth={self.cn.depth} thr={endgame_move} unsettled={n_unsettled} "
                f"max={unsettled_max} -> {'yose' if in_yose else 'not yet'}"
            )
        if in_yose:
            return self._yose_move(lead, reserve)

        self._log_rates(player)

        # ---- 親局面の humanSL 9段（8visits）→ 支配ガード ----
        # humanPolicy は root NN の出力で visits に依らない。難解のようにプローブバッチへ統合しないのは、
        # shortlist に hp が要るのと、支配ガードの手番（実測 約2割）でプローブを丸ごと省けるため
        stage_hp = self._run_query(
            "HumanSL",
            include_policy=True,
            ownership=False,
            visits=ENIGMA9_HP_CHILD_VISITS,
            extra_settings={"humanSLProfile": ENIGMA9_HUMAN_PROFILE, "ignorePreRootHistory": False},
        )
        if not stage_hp or "humanPolicy" not in stage_hp:
            self._log("HumanSL unavailable -> best move")
            return self._best_move(f"{self.LABEL}: humanSL unavailable, playing best move.")
        human_policy = stage_hp["humanPolicy"]
        hp_of = enigma9_hp_lookup(human_policy, self.game.board_size)
        best_hp = hp_of(best_gtp)
        dominant = float(self._setting("dominant_hp"))
        if best_hp >= dominant:
            self._log(f"Dominant: best {best_gtp} hp={best_hp:.3f} >= {dominant:.2f} -> best move")
            return self._best_move(
                f"{self.LABEL}: the best move is the obvious human move (hp {best_hp:.1%}), playing it."
            )

        # ---- 支払い上限 λ ----
        max_loss = float(self._setting("max_loss"))
        min_wr = float(self._setting("min_winrate"))
        lam = mimic_price_cap(
            lead, reserve, float(self._setting("spend_rate")), float(self._setting("free_loss")), max_loss
        )
        self._log(f"Budget: lead={lead:.2f} reserve={reserve:.1f} surplus={lead - reserve:.2f} lambda={lam:.2f}")

        # ---- プール（難解と同じ二段の漏斗: 生 loss の足切りは安全側・採否は検証値）----
        candidates, _n_searched = parity9_build_candidates(cands, player=player, min_visits=ENIGMA9_POOL_MIN_VISITS)
        pool = enigma9_admissible(candidates, best_gtp, max_loss, min_wr)
        if not pool:
            self._log(f"Pool: no admissible deviation (cap {max_loss:.2f}, min_wr {min_wr:.0%}) -> best move")
            return self._best_move(f"{self.LABEL}: no admissible deviation, playing best move.")
        floor = mimic_natural_floor(
            mimic_hp_top(human_policy, self.game.board_size),
            float(self._setting("min_human_policy")),
            float(self._setting("natural_ratio")),
        )
        shortlist = mimic_shortlist(pool, hp_of, floor, extra=int(self._setting("probe_extra") or 0))
        naturals = [c["gtp"] for c in shortlist if hp_of(c["gtp"]) >= floor]
        self._log(
            f"Natural: floor={floor:.3f} best_hp={best_hp:.3f} naturals={naturals} "
            f"pool={len(pool)} shortlist={len(shortlist)}"
        )

        # ---- 子局面プローブ（難解と同一条件・1バッチ並列）----
        probes, _ = self._probe_children([best_gtp] + [c["gtp"] for c in shortlist], player, parent_hp=False)
        best_probe = probes.get(best_gtp) or {}
        best_lead_after, _ = enigma9_verified_metrics(best_probe.get("clean"), player)
        best_e = self._expected_punish_of(best_probe, opponent)
        if best_lead_after is None or best_e is None:
            self._log("Best-move probe unavailable -> best move")
            return self._best_move(f"{self.LABEL}: best-move probe unavailable, playing best move.")

        trap_min = float(self._setting("trap_min_delta_e"))
        scored = []
        for c in shortlist:
            pr = probes.get(c["gtp"]) or {}
            lead_after, wr_after = enigma9_verified_metrics(pr.get("clean"), player)
            e_punish = self._expected_punish_of(pr, opponent)
            if lead_after is None or e_punish is None:
                self._log(f"Probe incomplete for {c['gtp']} -> dropped")
                continue
            vloss = best_lead_after - lead_after
            if vloss > max_loss:
                self._log(f"Drop {c['gtp']}: verified loss {vloss:.2f} > max_loss {max_loss:.2f} (raw {c['loss']:.2f})")
                continue
            if wr_after is not None and wr_after < min_wr:
                self._log(f"Drop {c['gtp']}: verified wr {wr_after:.1%} < floor {min_wr:.0%}")
                continue
            own_hp = hp_of(c["gtp"])
            delta_e = e_punish - best_e
            price = max(0.0, vloss) - delta_e
            kind = mimic_qualifies(own_hp, delta_e, floor, trap_min)
            scored.append(
                {**c, "vloss": vloss, "wr_after": wr_after, "e": e_punish, "delta_e": delta_e,
                 "price": price, "own_hp": own_hp, "kind": kind}
            )
            wr_txt = "n/a" if wr_after is None else f"{wr_after:.1%}"
            self._log(
                f"Score {c['gtp']}: vloss={vloss:.2f} (raw {c['loss']:.2f}) wr={wr_txt} E={e_punish:.2f} "
                f"dE={delta_e:+.2f} price={price:.2f} hp={own_hp:.3f} kind={kind or '-'}"
            )

        chosen = mimic_choose(scored, best_gtp, lam, float(self._setting("cost_slack")))
        if chosen is None:
            self._log(f"No qualifying deviation within lambda {lam:.2f} -> best move")
            self._start_ponder(best_gtp, probes.get(best_gtp), player)
            return self._best_move(f"{self.LABEL}: no natural or trap deviation within budget, playing best move.")

        self._log(
            f"Deviate: played {chosen['gtp']} (price={chosen['price']:.2f}, vloss={chosen['vloss']:.2f}, "
            f"dE={chosen['delta_e']:+.2f}, hp={chosen['own_hp']:.3f}, kind={chosen['kind']}, lambda={lam:.2f}) "
            f"instead of {best_gtp}"
        )
        self._start_ponder(chosen["gtp"], probes.get(chosen["gtp"]), player)
        self.ring_decision = {"kind": chosen["kind"], "trap": chosen["kind"] == "trap"}  # 輪の「罠」表示用
        return (
            Move.from_gtp(chosen["gtp"], player=player),
            f"{self.LABEL}: deviated to {chosen['gtp']} ({chosen['kind']}, price {chosen['price']:.2f}, "
            f"verified loss {chosen['vloss']:.2f}, extra expected punish {chosen['delta_e']:+.2f}, "
            f"hp {chosen['own_hp']:.1%}) instead of {best_gtp}; lead {lead:.2f}, budget per move {lam:.2f}.",
        )


# ===== 「韜晦」戦略 ai:veil9 / ai:veil13 / ai:veil19 の定数と純関数群 =====
# 設計: docs/superpowers/specs/2026-09-23-veil-strategy-design.md
#
# 勝ちを最優先にしたまま、自分の AI 最善手一致率（KaTrain の終局レポートの値）を絶対目標
# `<prefix>_target_rate` まで下げる。ほぼ損失ゼロの外し（free＝同値外し）は一致率に関係なく常に行い、
# 損をする外し（paid）は一致率が目標を超えている間（緊急度 u > 0）だけリードの余剰
# S = lead − reserve から払う。外しはすべて子局面プローブで検証し、最安帯の中で humanPolicy 最大の手を
# 選ぶ。罠（ΔE）は `<prefix>_trap_mode` で足す A/B 用の上乗せ層。ponder（先読み）は使わない。

VEIL_TARGET_FLOOR = 0.15         # この一致率以下へは払わない（理想帯 15〜35% の下端）
VEIL_URGENCY_WIDTH = 0.10        # 緊急度 u = (p_match − T) / これ を 0〜1 にクランプ
VEIL_STRICT_FREE = 0.1           # 劣勢（lead < VEIL_BEHIND_LIMIT）か p_match <= VEIL_TARGET_FLOOR のときの同値の閾値（目）
VEIL_BEHIND_LIMIT = -1.0         # これ未満のリードは劣勢扱い
VEIL_YOSE_FREE_WR_DROP = 0.01    # ヨセで着手後リードが reserve 未満のとき、同値外しに許す勝率低下
VEIL_CLOSE_WR = 0.9              # 最善手の着手後勝率がこれ未満なら「接戦」
VEIL_DECIDED_WR = 0.97           # 決着局面の勝率（即決経路・同値外しの勝率条件の免除）
VEIL_DECIDED_MARGIN = 3.0        # 決着局面の即決に要る reserve 超過分（目）
VEIL_TERMINAL_MAX = 0.10         # 終局帯の入れ替えに許す生の loss（目）
VEIL_TERMINAL_CLOSE_MAX = 0.05   # 同・|lead| < VEIL_TERMINAL_CLOSE_LEAD のとき（持碁の落とし穴を避ける）
VEIL_TERMINAL_CLOSE_LEAD = 3.0   # 終局帯の「接戦」の境（目）
VEIL_TERMINAL_MIN_VISITS = 10    # 終局帯の入れ替えに要る visits
VEIL_RAW_MARGIN = 0.3            # 生の loss の足切りに持たせる余裕（目）。生の loss はノイズが大きく検証で救える手がある
VEIL_TRAP_CREDIT = 0.5           # 罠の値段で ΔE を信用する割合（実損 ≈ 1.06×E・R²=0.18 なので半分だけ）
VEIL_TRAP_MIN_HP = 0.02          # 罠に要る humanPolicy（自然さの床は免除）
VEIL_TRAP_PROBES = 3             # 罠枠のプローブ数
VEIL_TRAP_RAW_EXTRA = 1.0        # 罠用プールの生の loss の上乗せ（目）
VEIL_TRAP_SWAP_MARGIN = 0.3      # 素の外し P を罠 Q に替えるのに要る値段の差（目）
VEIL_HP_TIE = 0.02               # hp の同点幅（この差以内なら余剰がある手番は着手後勝率を優先）
VEIL_BLUNDER_MIN_HP = 0.15       # 失着の手に要る humanPolicy の絶対床（spec §13）
VEIL_BLUNDER_MIN_WR = 0.95       # 失着の前の root 勝率と、打った後の検証済み勝率の床（min_winrate より厳しい）
VEIL_BLUNDER_MARGIN = 5.0        # 失着の後の検証済みリードに要る reserve の上積み（目）
VEIL_BLUNDER_VISITS = 1500       # 失着の検証プローブ（クリーン解析）の visits
VEIL_BLUNDER_PROBES = 2          # 深く検証する失着候補の数（hp の高い順）
VEIL_BLUNDER_RAW_MARGIN = 2.0    # 失着候補の生の loss の上の足切りに持たせる余裕（目）
VEIL_BLUNDER_PROB = 0.5          # ON で資格のある手番に実際に打つ確率（影の計測の後に見直す）
VEIL_FORCED_PROBES = 4           # 最善手しか無い手番の外しで検証する候補の数（hp の高い順・spec §14）
# 序盤の研究外し（spec §15.3）で窓の手番を任せる戦略キー＝同じ盤サイズの難解＋（ハーネスもこの表で任せる先の設定の節を知る）
VEIL_OPEN_DELEGATES = {9: AI_ENIGMA_9_PLUS, 13: AI_ENIGMA_13_PLUS, 19: AI_ENIGMA_19_PLUS}
_VEIL_EPS = 1e-9                 # 上限比較の浮動小数の許容誤差


def veil_tally(nodes, ai_player):
    """終局レポート（`game_report`）と同じ定義で両者の AI 最善手一致数と分母を返す: (mine, n_mine, opp, n_opp)。

    nodes は `cn.nodes_from_root`（root 込みでよい）。着手があり root でないノードのうち `points_lost` が
    None でないものが分母、そのうち親局面の解析が完了していて `candidate_moves[0]` と着手の gtp が
    一致するものが分子（`game_report` の ai_top_move_count と同一式）。パスも数え、相手は切り揃えない
    （切り揃えるのは比較用の `parity9_match_tally` だけ）。
    """
    counts = {"B": [0, 0], "W": [0, 0]}
    for n in nodes:
        if not n.move or n.is_root:
            continue
        if n.points_lost is None:
            continue
        row = counts[n.player]
        row[1] += 1
        parent = n.parent
        if parent.analysis_complete:
            cands = parent.candidate_moves
            if cands and cands[0]["move"] == n.move.gtp():
                row[0] += 1
    opp = "W" if ai_player == "B" else "B"
    return counts[ai_player][0], counts[ai_player][1], counts[opp][0], counts[opp][1]


def veil_urgency(mine, n, target, width=VEIL_URGENCY_WIDTH, floor=VEIL_TARGET_FLOOR):
    """この手も一致させた場合の一致率 p_match = (mine+1)/(n+1) と緊急度 u（0〜1）を返す: (p_match, u)。

    u = clamp((p_match − target) / width, 0, 1)。p_match <= floor なら u = 0（15% 未満へ無駄に払わない）。
    u > 0 が「ゲートが開いている」＝支払う外しと明らかな一手の外しが許される。u == 0 でも同値外しは続ける。
    """
    p_match = (mine + 1) / (n + 1)
    if p_match <= floor:
        return p_match, 0.0
    if width <= 0:
        return p_match, 1.0 if p_match > target else 0.0
    return p_match, min(1.0, max(0.0, (p_match - target) / width))


def veil_free_limit(free_loss, lead, p_match, behind_limit=VEIL_BEHIND_LIMIT, floor=VEIL_TARGET_FLOOR,
                    strict=VEIL_STRICT_FREE):
    """同値外しの閾値 F_eff（目）。劣勢（lead < behind_limit）か p_match <= floor では strict まで下げる。"""
    if lead < behind_limit or p_match <= floor:
        return min(free_loss, strict)
    return free_loss


def veil_allowance(lead, reserve, spend_rate, free, cap, u):
    """支払う外し1回の許容損失 A_t と余剰 S を返す: (A_t, S)。

    S = lead − reserve。u == 0 か S <= 0 なら A_t = 0（支払う外しなし）。それ以外は
    A_lead = max(free, min(cap, spend_rate × S))、A_t = min(S, free + u × (A_lead − free))。
    cap はヨセ前 max_loss・ヨセ中 yose_max_loss。max(free, …) を先に取るので cap < free でも
    A_t は u について減らない。A_t <= S なので支払う外しだけで reserve を割ることはない。
    """
    surplus = lead - reserve
    if u <= 0 or surplus <= 0:
        return 0.0, surplus
    a_lead = max(free, min(cap, spend_rate * surplus))
    return min(surplus, free + u * (a_lead - free)), surplus


def veil_natural_floor(hp_top, min_hp, ratio, dominant):
    """「人間らしい外し」に要求する humanPolicy の床。

    明らかな一手（dominant）の手番は絶対床 min_hp だけ（第一感が1点に集中しているので相対床を掛けると
    代替手が消える）。それ以外は `mimic_natural_floor`＝max(min_hp, ratio × hp_top)。
    """
    if dominant:
        return min_hp
    return mimic_natural_floor(hp_top, min_hp, ratio)


def veil_prefilter(pool0, raw_cap):
    """生の loss（relativePointsLost）が raw_cap 以下の候補（pass は除く）。プローブ前の足切り（クエリ0本）。"""
    return [c for c in pool0 if c["gtp"] != "pass" and c["loss"] <= raw_cap]


def veil_shortlist(naturals, trap_cands, hp_of, band_cap, probe_hp, probe_cheap, trap_probes,
                   trusted_visits=ENIGMA9_TRUSTED_VISITS):
    """子局面プローブに回す候補を (自然枠, 罠枠) で返す。

    自然枠: 生の loss が band_cap 以内の自然な候補から hp 降順に probe_hp 手（同点は loss → gtp）、
    残りから生の loss の安い順に probe_cheap 手（同点は visits 多い順 → gtp）。
    罠枠: 罠用の候補のうち自然枠に入らなかった手から、`enigma9_shortlist_spread` で loss の範囲に
    等間隔に trap_probes 手（0 なら空）。罠枠の有無で自然枠は変わらない（罠 ON/OFF のクエリ列は罠枠だけが違う）。
    """
    band = [c for c in naturals if c["loss"] <= band_cap]
    top = sorted(band, key=lambda c: (-hp_of(c["gtp"]), c["loss"], c["gtp"]))[: max(0, int(probe_hp))]
    taken = {c["gtp"] for c in top}
    rest = sorted(
        [c for c in band if c["gtp"] not in taken],
        key=lambda c: (c["loss"], -c.get("visits", 0), c["gtp"]),
    )
    nat = top + rest[: max(0, int(probe_cheap))]
    taken = {c["gtp"] for c in nat}
    if int(trap_probes) <= 0:
        return nat, []
    trap_rest = [c for c in trap_cands if c["gtp"] not in taken]
    return nat, enigma9_shortlist_spread(trap_rest, 0, int(trap_probes), trusted_visits)


@dataclass
class VeilCtx:
    """1手番の判定に使う値（`veil_classify` / `veil_trap_ok` 共通）。lead は打つ側視点の root lead。"""

    lead: float
    reserve: float
    surplus: float            # S = lead − reserve
    urgency: float            # u（0 = ゲート閉）
    p_match: float            # この手も一致させた場合の一致率
    f_eff: float              # 同値外しの閾値
    allowance: float          # 支払う外しの許容損失 A_t'（明らかな一手なら dominant_max_loss で絞った後）
    trap_cap: float           # 罠の vloss 上限（ヨセ前 max_loss・ヨセ中 yose_max_loss。明らかな一手は dominant_max_loss でも頭打ち）
    min_winrate: float
    free_wr_drop: float
    in_yose: bool
    close: bool               # 接戦（lead < reserve または最善手の着手後勝率 < VEIL_CLOSE_WR）
    close_drift: float        # この局の接戦中の同値外しの vloss 累計
    close_drift_cap: float    # 0 で上限なし
    trap_min_delta_e: float


def veil_cons_loss(vloss, raw, visits, trusted):
    """保守的な損失 cons。十分に読まれた候補（visits >= trusted）は生の loss も見て大きいほう、それ以外は検証値。"""
    if raw is not None and visits >= trusted:
        return max(vloss, raw)
    return vloss


def veil_near_free_ok(cost, wr_drop, wr_after, lead_after, ctx):
    """同値外し（free）の安全条件（自然さと接戦の累計は呼び出し側）。

    cost <= F_eff かつ（1手の勝率低下 <= free_wr_drop または着手後勝率 >= VEIL_DECIDED_WR）かつ
    ヨセでは（着手後リード >= reserve または勝率低下 <= VEIL_YOSE_FREE_WR_DROP）。勝率が取れなければ不可。
    """
    if cost > ctx.f_eff + _VEIL_EPS or wr_drop is None or wr_after is None:
        return False
    if not (wr_drop <= ctx.free_wr_drop + _VEIL_EPS or wr_after >= VEIL_DECIDED_WR):
        return False
    if ctx.in_yose:
        holds_reserve = lead_after is not None and lead_after >= ctx.reserve
        if not (holds_reserve or wr_drop <= VEIL_YOSE_FREE_WR_DROP + _VEIL_EPS):
            return False
    return True


def veil_paid_ok(cost, wr_after, ctx):
    """支払う外し（paid）の条件: ゲートが開いていて余剰があり、cost <= A_t'、lead − cost >= reserve、
    着手後勝率 >= min_winrate。"""
    return (
        ctx.urgency > 0
        and ctx.surplus > 0
        and cost <= ctx.allowance + _VEIL_EPS
        and ctx.lead - cost >= ctx.reserve - _VEIL_EPS
        and wr_after is not None
        and wr_after >= ctx.min_winrate
    )


def veil_close_drift_ok(close, drift, vloss, cap):
    """接戦中の同値外しの累計上限（cap <= 0 なら上限なし）。drift + max(0, vloss) <= cap なら可。"""
    if cap <= 0 or not close:
        return True
    return drift + max(0.0, vloss) <= cap + _VEIL_EPS


def veil_classify(c, ctx):
    """素の外し（自然な候補）の種類と値段を返す: (kind, cost)。kind は "free" / "paid" / None。

    c は {"cons", "vloss", "wr_drop", "wr_after", "lead_after"}。cost = max(0, cons)（500v のノイズで負になりうる）。
    同値の条件を満たせば一致率に関係なく free、満たさなければゲートと余剰の範囲で paid。
    """
    cost = max(0.0, c["cons"])
    if veil_near_free_ok(cost, c.get("wr_drop"), c.get("wr_after"), c.get("lead_after"), ctx) and veil_close_drift_ok(
        ctx.close, ctx.close_drift, c["vloss"], ctx.close_drift_cap
    ):
        return "free", cost
    if veil_paid_ok(cost, c.get("wr_after"), ctx):
        return "paid", cost
    return None, cost


def veil_choose(scored, slack, prefer_safe, hp_tie=VEIL_HP_TIE):
    """種類の付いた候補（kind が真）から1手を選ぶ。該当なしは None。

    cost の最小値 c0 から slack 以内の帯で humanPolicy 最大（決定的）。prefer_safe（余剰がある手番）なら
    hp の差が hp_tie 以内の手のうち着手後勝率が高い手を優先し、それでも同点なら cost 昇順 → gtp 昇順。
    prefer_safe でなければ hp 降順 → cost 昇順 → gtp 昇順。
    scored: [{"gtp", "kind", "cost", "hp", "wr_after"}]。
    """
    eligible = [c for c in scored if c.get("kind")]
    if not eligible:
        return None
    cheapest = min(c["cost"] for c in eligible)
    band = [c for c in eligible if c["cost"] <= cheapest + slack + _VEIL_EPS]
    if prefer_safe:
        top_hp = max(c["hp"] for c in band)
        tied = [c for c in band if c["hp"] >= top_hp - hp_tie - _VEIL_EPS]
        return min(
            tied,
            key=lambda c: (-(c["wr_after"] if c.get("wr_after") is not None else -1.0), c["cost"], c["gtp"]),
        )
    return min(band, key=lambda c: (-c["hp"], c["cost"], c["gtp"]))


def veil_trap_price(vloss, delta_e, credit=VEIL_TRAP_CREDIT):
    """罠の値段 = max(0, vloss) − credit × ΔE（E は集計でしか較正されていないので半分だけ信用する）。"""
    return max(0.0, vloss) - credit * delta_e


def veil_trap_ok(t, ctx):
    """罠（`<prefix>_trap_mode` の上乗せ層）の判定。返り値 (ok, price)（ΔE か find_hp が無ければ (False, None)）。

    t は {"vloss", "d_e", "find", "hp", "wr_after"}。
    1. 資格: ΔE >= trap_min_delta_e、find_hp <= ENIGMA9_GAMBLE_MAX_FIND、hp >= VEIL_TRAP_MIN_HP（自然さの床は免除）。
    2. 安全（vloss で判定・値段では割り引かない）: max(0, vloss) <= trap_cap、lead − max(0, vloss) >= reserve、
       着手後勝率 >= min_winrate。
    3. 値段: ゲートが開いていれば price <= A_t'、閉じていれば price <= 0 かつ max(0, vloss) <= F_eff かつ
       p_match > VEIL_TARGET_FLOOR。
    """
    d_e, find = t.get("d_e"), t.get("find")
    if d_e is None or find is None:
        return False, None
    price = veil_trap_price(t["vloss"], d_e)
    paid = max(0.0, t["vloss"])
    if d_e < ctx.trap_min_delta_e or find > ENIGMA9_GAMBLE_MAX_FIND or t.get("hp", 0.0) < VEIL_TRAP_MIN_HP:
        return False, price
    wr_after = t.get("wr_after")
    if paid > ctx.trap_cap + _VEIL_EPS or ctx.lead - paid < ctx.reserve - _VEIL_EPS:
        return False, price
    if wr_after is None or wr_after < ctx.min_winrate:
        return False, price
    if ctx.urgency > 0:
        return price <= ctx.allowance + _VEIL_EPS, price
    ok = price <= _VEIL_EPS and paid <= ctx.f_eff + _VEIL_EPS and ctx.p_match > VEIL_TARGET_FLOOR
    return ok, price


def veil_merge_trap(plain, traps, swap_margin=VEIL_TRAP_SWAP_MARGIN):
    """素の外し P（`veil_choose` の結果・None 可）と合格した罠の列から最終の1手を返す。

    罠 Q は値段最小（同点は hp 降順 → gtp）。P があれば P、ただし Q の値段が P の cost より swap_margin 以上
    安ければ Q。P が無ければ Q（外しが1回増える）。P があれば戻り値は必ず非 None。
    """
    best_trap = min(traps, key=lambda t: (t["price"], -t.get("hp", 0.0), t["gtp"])) if traps else None
    if plain is None:
        return best_trap
    if best_trap is not None and best_trap["price"] <= plain["cost"] - swap_margin + _VEIL_EPS:
        return best_trap
    return plain


def veil_terminal_limit(lead):
    """終局帯で最善手から外してよい生の loss の上限。|lead| < VEIL_TERMINAL_CLOSE_LEAD なら厳しい側。"""
    return VEIL_TERMINAL_CLOSE_MAX if abs(lead) < VEIL_TERMINAL_CLOSE_LEAD else VEIL_TERMINAL_MAX


def veil_terminal_capped(lead, close_drift_cap):
    """終局帯の外しに接戦の累計上限が効くか（close_drift_cap > 0 かつ |lead| < VEIL_TERMINAL_CLOSE_LEAD）。"""
    return close_drift_cap > 0 and abs(lead) < VEIL_TERMINAL_CLOSE_LEAD


def veil_terminal_swap(candidates, best_gtp, hp_of, floor, lead, dominant, urgency, close_drift=0.0,
                       close_drift_cap=0.0):
    """終局帯の入れ替え（ダメ詰めの順番入れ替え＝レポート上の不一致）。候補が無ければ None。

    candidates は `parity9_build_candidates` の {"gtp", "loss", "visits", "wr"}。最善手でも pass でもなく、
    visits >= VEIL_TERMINAL_MIN_VISITS、生の loss <= `veil_terminal_limit(lead)`、hp >= floor の手のうち hp 最大
    （同点は loss → gtp）。明らかな一手（dominant）でゲートが閉じていれば不可。`veil_terminal_capped` が真
    （close_drift_cap > 0 かつ |lead| < VEIL_TERMINAL_CLOSE_LEAD）なら、累計 close_drift + max(0, loss) が上限を超える手は除く。
    返り値は候補 dict に "hp" を足したもの。
    """
    if dominant and urgency <= 0:
        return None
    limit = veil_terminal_limit(lead)
    capped = veil_terminal_capped(lead, close_drift_cap)
    pool = []
    for c in candidates:
        if c["gtp"] in (best_gtp, "pass") or c.get("visits", 0) < VEIL_TERMINAL_MIN_VISITS:
            continue
        if c["loss"] > limit + _VEIL_EPS:
            continue
        hp = hp_of(c["gtp"])
        if hp < floor:
            continue
        if capped and close_drift + max(0.0, c["loss"]) > close_drift_cap + _VEIL_EPS:
            continue
        pool.append({**c, "hp": hp})
    if not pool:
        return None
    return min(pool, key=lambda c: (-c["hp"], c["loss"], c["gtp"]))


def veil_blunder_candidates(candidates, best_gtp, best_hp, hp_of, ratio, cap, max_loss,
                            min_hp=VEIL_BLUNDER_MIN_HP, raw_margin=VEIL_BLUNDER_RAW_MARGIN,
                            limit=VEIL_BLUNDER_PROBES):
    """失着の候補（クエリ 0 本）: 深く検証する手を hp の高い順に最大 limit 手。

    spec §13.3 手順4。hp が最善手の ratio 倍以上＝9段 humanSL 自身が迷う局面なので『難しい局面』の条件を兼ねる。
    candidates は `_veil_candidates` の {"gtp", "loss", "visits", "wr"}、hp_of は gtp → humanPolicy。
    best_gtp・pass 以外で、hp >= max(min_hp, ratio × best_hp) かつ cap < 生の loss <= max_loss + raw_margin の手を、
    hp の降順（同点は gtp の昇順）に並べて先頭 limit 手。返り値は候補 dict のコピーに "hp" を足したもの（元は変えない）。
    """
    floor = max(min_hp, ratio * best_hp)
    pool = []
    for c in candidates:
        if c["gtp"] in (best_gtp, "pass"):
            continue
        if not cap < c["loss"] <= max_loss + raw_margin + _VEIL_EPS:
            continue
        hp = hp_of(c["gtp"])
        if hp < floor:
            continue
        pool.append({**c, "hp": hp})
    pool.sort(key=lambda c: (-c["hp"], c["gtp"]))
    return pool[:limit]


def veil_blunder_ok(row, cap, max_loss, reserve, lead, margin=VEIL_BLUNDER_MARGIN, min_wr=VEIL_BLUNDER_MIN_WR):
    """失着の資格（spec §13.3 手順6）。row は深い検証の {"vloss", "lead_after", "wr_after", ...}、lead は root リード
    （通常の解析・打つ側視点）。

    cap < vloss <= max_loss（通常の支払い上限を超え、失着の上限以内）かつ lead_after >= reserve + margin かつ
    lead − max(0, vloss) >= reserve + margin（root リード基準・不変条件 kind blunder と同じ式）かつ wr_after >= min_wr。
    深い読みと root リードの両方で reserve + margin が残る手だけ（root リードが深い読みより小さい探索のゆれで、
    資格を通った手が不変条件で落ちないように）。lead かどれかの値が None なら False。
    """
    vloss, lead_after, wr_after = row.get("vloss"), row.get("lead_after"), row.get("wr_after")
    if lead is None or vloss is None or lead_after is None or wr_after is None:
        return False
    return (
        cap < vloss <= max_loss + _VEIL_EPS
        and lead_after >= reserve + margin - _VEIL_EPS
        and lead - max(0.0, vloss) >= reserve + margin - _VEIL_EPS
        and wr_after >= min_wr - _VEIL_EPS
    )


def veil_blunder_pick(rows):
    """資格のある失着から1手（spec §13.3 手順6）: hp 最大、同点は vloss の小さい方、さらに同点は gtp の昇順。空なら None。"""
    if not rows:
        return None
    return min(rows, key=lambda r: (-r["hp"], r["vloss"], r["gtp"]))


def veil_forced_candidates(candidates, best_gtp, hp_of, floor, cap, raw_margin=VEIL_RAW_MARGIN,
                           limit=VEIL_FORCED_PROBES):
    """最善手しか無い手番の外しの候補（spec §14.3 手順4・クエリ 0 本）。

    candidates は `_veil_candidates` の {"gtp", "loss", "visits", "wr"}、hp_of は gtp → humanPolicy、floor は通常の層と
    同じ自然さの床、cap は cap_f = min(上限, lead − forced_min_lead)。best_gtp・pass 以外で、生の loss <= cap + raw_margin
    かつ hp >= floor の手を、hp の降順（同点は gtp の昇順）に並べて先頭 limit 手。生の loss の下限は置かない（通常の層の
    条件で落ちた安い手も拾い直す）。返り値は候補 dict のコピーに "hp" を足したもの（元は変えない）。
    """
    pool = []
    for c in candidates:
        if c["gtp"] in (best_gtp, "pass") or c["loss"] > cap + raw_margin + _VEIL_EPS:
            continue
        hp = hp_of(c["gtp"])
        if hp < floor:
            continue
        pool.append({**c, "hp": hp})
    pool.sort(key=lambda c: (-c["hp"], c["gtp"]))
    return pool[:limit]


def veil_forced_ok(row, max_loss, lead, min_lead, min_wr):
    """最善手しか無い手番の外しの資格（spec §14.3 手順6）。row は検証済みの {"cost", "lead_after", "wr_after", ...}
    （cost = max(0, cons)・打つ側視点）、lead は root リード。

    cost <= max_loss かつ lead_after >= min_lead かつ lead − cost >= min_lead（root リード基準・不変条件 kind forced と
    同じ式）かつ wr_after >= min_wr。lead かどれかの値が None なら False。
    """
    cost, lead_after, wr_after = row.get("cost"), row.get("lead_after"), row.get("wr_after")
    if lead is None or cost is None or lead_after is None or wr_after is None:
        return False
    return (
        cost <= max_loss + _VEIL_EPS
        and lead_after >= min_lead - _VEIL_EPS
        and lead - cost >= min_lead - _VEIL_EPS
        and wr_after >= min_wr - _VEIL_EPS
    )


def veil_forced_pick(rows):
    """資格のある手から1手（spec §14.3 手順6）: hp 最大、同点は cost の小さい方、さらに同点は gtp の昇順。空なら None。"""
    if not rows:
        return None
    return min(rows, key=lambda r: (-r["hp"], r["cost"], r["gtp"]))


def veil_open_index(depth, n_setup):
    """序盤の窓の番号（spec §15.3 手順2）: 打つ手の直前の手数 depth ＋ root の置き石の数 n_setup。打つ手の番号は index + 1。

    board_watch が相手の初手を root の置き石として取り込んだ局でも手数がずれない。局の途中で盤を取り込み直すと
    盤上の石はすべて root の置き石になる＝index が大きく窓の外になる（途中から研究外しを始めない）。
    """
    return int(depth) + int(n_setup)


def veil_open_window(index, open_moves):
    """序盤の窓の中か（spec §15.3 手順2）: open_moves > 0 かつ index < open_moves。open_moves は float や None で
    来ることがあるので int に丸める（None・0 以下は OFF）。"""
    n = int(open_moves or 0)
    return n > 0 and index < n


def veil_open_ok(chosen):
    """任せた手の確認（spec §15.3 手順6）: None でも pass でもないこと。通常解析の候補に無い手も通す（難解と同じ）。"""
    return chosen is not None and chosen != "pass"


def veil_decided_verified_ok(vloss, wr_after, f_eff, lead, reserve, min_winrate, margin=VEIL_RAW_MARGIN):
    """S13 の即決を打つ前の確認（2手のプローブ）。生の loss だけを信じると親局面の読み落としを打つ
    （2026-09-25・生 0.36 目 → 実損 16.3 目で持碁）。margin はプローブのノイズ（±0.2〜0.3 目）の分。

    vloss は best と候補の子局面リードの差（検証済み損失）、wr_after は候補の着手後勝率（どちらも打つ側視点）、
    lead は root リード。vloss <= f_eff + margin かつ lead − max(0, vloss) >= reserve かつ wr_after >= min_winrate
    なら True。vloss か wr_after が None（プローブ欠落）なら False。
    """
    if vloss is None or wr_after is None:
        return False
    return (
        vloss <= f_eff + margin + _VEIL_EPS
        and lead - max(0.0, vloss) >= reserve - _VEIL_EPS
        and wr_after >= min_winrate - _VEIL_EPS
    )


def veil_invariant_ok(chosen, best, cand_gtps, kind, bounds):
    """選んだ手の最終確認（S19）。違反なら False（呼び出し側は ERROR ログ＋最善手）。

    共通: chosen が通常解析の候補 cand_gtps に含まれ、best でも pass でもないこと。種類ごとの上限（bounds のキー）:
    free / decided: cost <= f_eff。paid: cost <= allowance かつ lead − cost >= reserve。
    trap: price <= allow かつ max(0, vloss) <= trap_cap かつ lead − max(0, vloss) >= reserve。
    terminal: raw <= limit。
    blunder: vloss <= max_loss かつ lead − max(0, vloss) >= reserve + margin かつ wr_after >= min_wr。
    forced: cost <= max_loss かつ lead − max(0, cost) >= min_lead かつ wr_after >= min_wr。
    それ以外の kind・キー欠落・None は False。
    """
    if chosen is None or chosen == best or chosen == "pass" or chosen not in cand_gtps:
        return False
    try:
        if kind in ("free", "decided"):
            return bounds["cost"] <= bounds["f_eff"] + _VEIL_EPS
        if kind == "paid":
            return (
                bounds["cost"] <= bounds["allowance"] + _VEIL_EPS
                and bounds["lead"] - bounds["cost"] >= bounds["reserve"] - _VEIL_EPS
            )
        if kind == "trap":
            paid = max(0.0, bounds["vloss"])
            return (
                bounds["price"] <= bounds["allow"] + _VEIL_EPS
                and paid <= bounds["trap_cap"] + _VEIL_EPS
                and bounds["lead"] - paid >= bounds["reserve"] - _VEIL_EPS
            )
        if kind == "terminal":
            return bounds["raw"] <= bounds["limit"] + _VEIL_EPS
        if kind == "blunder":
            paid = max(0.0, bounds["vloss"])
            return (
                bounds["vloss"] <= bounds["max_loss"] + _VEIL_EPS
                and bounds["lead"] - paid >= bounds["reserve"] + bounds["margin"] - _VEIL_EPS
                and bounds["wr_after"] >= bounds["min_wr"] - _VEIL_EPS
            )
        if kind == "forced":
            paid = max(0.0, bounds["cost"])
            return (
                bounds["cost"] <= bounds["max_loss"] + _VEIL_EPS
                and bounds["lead"] - paid >= bounds["min_lead"] - _VEIL_EPS
                and bounds["wr_after"] >= bounds["min_wr"] - _VEIL_EPS
            )
    except (KeyError, TypeError):
        return False
    return False


def veil_decision_record(**fields):
    """`Decision:` 行の JSON（ASCII のみ・キー順固定・float は小数3桁・NaN/inf は null）。"""

    def clean(v):
        if v is None or isinstance(v, (bool, int, str)):
            return v
        if isinstance(v, float):
            return None if math.isnan(v) or math.isinf(v) else round(v, 3)
        if isinstance(v, (list, tuple)):
            return [clean(x) for x in v]
        if isinstance(v, dict):
            return {str(k): clean(x) for k, x in v.items()}
        return str(v)

    return json.dumps({k: clean(v) for k, v in fields.items()}, ensure_ascii=True, sort_keys=True)


# ===== 一致率ひかえめ（韜晦）の序盤の研究外し（spec §15）: 窓の手番を任せる難解＋ =====
# 難解＋から ponder（着手後の先読み）を止めただけの派生クラス。@register_strategy は付けない（戦略の一覧に出さない）。
# KEY_PREFIX・LABEL・SETTING_DEFAULTS は難解＋のまま＝ユーザー設定の難解＋のキーと sticky フラグ（`_enigma9plus_endgame`
# など）の名前を保つ。クラス名は Strategy で終わる（ハーネスのログの正規表現 `^\[\w+Strategy\] ` が難解＋の Pool / Score /
# Deviate / Gamble / Overdraft の行を拾う）。ponder を止める理由は spec §3.1（監視対局で自ノードのフル解析が後回しになり、
# 相手の手がレポートで 200v の最善手と比べられる＝相手の一致率の基準がぶれる）。止めても手の選び方は変わらない。


class VeilOpenEnigma9PlusStrategy(Enigma9PlusStrategy):
    """韜晦9路の序盤の窓で手を任せる難解＋9路（ponder を起動しない）。"""

    def _ponder_applies(self):
        return False


class VeilOpenEnigma13PlusStrategy(Enigma13PlusStrategy):
    """韜晦13路の序盤の窓で手を任せる難解＋13路（ponder を起動しない）。"""

    def _ponder_applies(self):
        return False


class VeilOpenEnigma19PlusStrategy(Enigma19PlusStrategy):
    """韜晦19路の序盤の窓で手を任せる難解＋19路（ponder を起動しない）。"""

    def _ponder_applies(self):
        return False


# 盤サイズ → 任せる先のクラス（戦略キーは VEIL_OPEN_DELEGATES）
_VEIL_OPEN_CLASSES = {
    9: VeilOpenEnigma9PlusStrategy,
    13: VeilOpenEnigma13PlusStrategy,
    19: VeilOpenEnigma19PlusStrategy,
}


@register_strategy(AI_VEIL_9)
class Veil9Strategy(Enigma9Strategy):
    """9路専用「韜晦」戦略＝勝ちを最優先にしたまま、自分の AI 最善手一致率を絶対目標まで下げる。

    一致率は KaTrain の終局レポートの値（`veil_tally`＝`game_report` と同一定義）。手番は3段:
    (i) 候補が最善手しか無い → 最善手、(ii) 最善手の humanPolicy が dominant_hp 以上（明らかな一手）→
    一致率が目標を超えているとき（u > 0）だけ dominant_max_loss までで外す、(iii) それ以外 → ほぼ損失ゼロの
    外し（free）は常に、損をする外し（paid）は u > 0 のときだけ余剰 S = lead − reserve の範囲で払う。
    外し（終局帯の手を除く）は子局面プローブ（clean 500v + humanSL 8v）で検証し、最安帯の中で
    humanPolicy 最大を選ぶ（決着局面の即決は生の loss で選んだ1手を best と2手だけプローブして確かめる）。
    罠（trap_mode）は ΔE の上乗せ層。ヨセは委譲しない・ponder は起動しない（序盤の窓で任せる難解＋も ponder を止めた派生クラス）。全分岐のフェイルセーフは最善手。
    失着の層（blunder_mode・spec §13・既定 OFF）は S9b で、9段でも迷う局面で支払い上限 max_loss を超える候補を
    深い読み（クリーン VEIL_BLUNDER_VISITS）で確かめ、LOG（1）は `Decision:` に記録するだけ、ON（2）は資格のある手番の
    VEIL_BLUNDER_PROB の割合で1局 blunder_per_game 回まで打つ（勝ちの安全条件 reserve・min_winrate は緩めない）。
    最善手しか無い手番の外し（forced_mode・spec §14・既定 OFF）は、通常の流れが最善手で終わる4つの出口
    （no_pool / no_natural / no_shortlist / none_qualified）で、打った後にリード forced_min_lead・勝率
    forced_min_winrate が残り損が forced_max_loss（ヨセは yose_max_loss）以下の 9段らしい手を探し、LOG（1）は
    記録だけ、ON（2）は打つ（u > 0 のときだけ）。
    序盤の研究外し（open_moves・spec §15・既定 OFF）は S4b（S4 の直後）で、index = cn.depth ＋ root の置き石の数 <
    open_moves の手番を、同じ盤サイズの難解＋（ponder を止めた派生クラス・ユーザー設定の難解＋の節のまま）に任せる
    （相手の直前パスと p_match <= VEIL_TARGET_FLOOR の手番は任せない）。窓の中は要件1・5・7の代わりに難解＋の挙動。

    難解（Enigma9Strategy）からは generate_move（時間ログ）・_setting・_log・_best_move・_run_query・
    _probe_children・_cancel_ponder・_terminal_band_move を継承して使う。13/19路は属性だけ差し替えたサブクラス。
    sticky な状態は `game._veil_state[KEY_PREFIX]`（endgame・close_drift・ledger・blunders・forced（ON で打った数・
    打ったときだけ作る）・opening（序盤の窓で難解＋が最善手と違う手を打った数・打ったときだけ作る））。
    設計: docs/superpowers/specs/2026-09-23-veil-strategy-design.md
    """

    BOARD_LEN = 9
    KEY_PREFIX = "veil9"
    LABEL = "Veil9"
    SETTING_DEFAULTS = {
        "target_rate": 0.40,        # 目標一致率（9路は下限 35〜45% が実測済み）
        "reserve": 3.0,             # 支払う外し・罠の後にも残すリード（目）＝勝ちの安全条件
        "min_winrate": 0.85,        # 支払う外しと罠の着手後勝率フロア＝勝ちの安全条件
        "free_loss": 0.2,           # 同値外しの閾値（目）
        "free_wr_drop": 0.03,       # 同値外しで許す1手の勝率低下
        "close_drift_cap": 0.0,     # 接戦中の同値外し vloss の1局あたり累計上限（0 = 上限なし）
        "spend_rate": 0.5,          # 余剰のうち1回に使う割合
        "max_loss": 3.0,            # 支払い上限（ヨセ前・目）。罠の vloss のハード上限も兼ねる
        "yose_max_loss": 1.0,       # ヨセ中の支払い上限（目・罠も同じ）。0 で同値のみ
        "dominant_hp": 0.8,         # 「明らかな一手」の閾値（1.01 で OFF）
        "dominant_max_loss": 1.5,   # 明らかな一手で許す損失（目・上限を絞るだけ）
        "min_human_policy": 0.05,   # 自然さの絶対床
        "natural_ratio": 0.2,       # 自然さの相対床（第一感比）
        "cost_slack": 0.3,          # 最安帯の幅（目）
        "trap_mode": False,         # 罠の上乗せ層（A/B 用）
        "trap_min_delta_e": 0.5,    # 罠とみなす ΔE（目）
        "blunder_mode": 0,          # 失着の層（spec §13）: 0 OFF / 1 記録のみ（影）/ 2 ON
        "blunder_max_loss": 6.0,    # 失着の上限（検証済み損失・目）
        "blunder_per_game": 1,      # 1局で打つ失着の上限（ON のとき）
        "blunder_hp_ratio": 0.7,    # 失着の手の hp ÷ 最善手の hp の下限（9段 humanSL）
        "forced_mode": 0,           # 最善手しか無い手番の外し（spec §14）: 0 OFF / 1 記録のみ（影）/ 2 ON
        "forced_min_lead": 1.0,     # 打った後に残すリード（目・root リード − 損と検証済みリードの両方）
        "forced_min_winrate": 0.70,  # 打った後の検証済み勝率の下限
        "forced_max_loss": 5.0,     # 1手の損の上限（検証済み・目。ヨセは yose_max_loss）
        "open_moves": 0,            # 序盤の研究外し（spec §15）: 打つ手の番号（両者の通算）がこの値以下の手番を難解＋に任せる（0 = OFF）
    }
    # スライダーにしない盤サイズ別の値（spec §6.1）
    VEIL_BOARD = {"endgame_move": 30, "unsettled_max": 8, "trusted_visits": 100, "probe_hp": 3, "probe_cheap": 2}

    def _veil_state(self):
        """この局の sticky 状態（Game に載るので対局ごとに作り直される）。"""
        state = getattr(self.game, "_veil_state", None)
        if not isinstance(state, dict):
            state = {}
            setattr(self.game, "_veil_state", state)
        return state.setdefault(self.KEY_PREFIX, {"endgame": False, "close_drift": 0.0, "ledger": [], "blunders": 0})

    def _veil_punish(self, probe, opponent):
        """子局面プローブから (E, find_hp) を返す（不完全なら (None, None)）。"""
        clean, hp_child = (probe or {}).get("clean"), (probe or {}).get("hp")
        if not clean or not clean.get("moveInfos") or not hp_child or "humanPolicy" not in hp_child:
            return None, None
        replies, _best_reply = enigma9_reply_table(clean["moveInfos"], opponent)
        if not replies:
            return None, None
        hp_of = enigma9_hp_lookup(hp_child["humanPolicy"], self.game.board_size)
        e_punish, _coverage = enigma9_expected_punish(replies, hp_of)
        return e_punish, enigma9_reply_findability(replies, hp_of)

    def _veil_finish(self, result, info, tier, kind, **fields):
        """1手の結論を記録して返す（last_decision_info・`Decision:` 行・ledger）。result は (Move, 理由)。"""
        move = result[0]
        record = {k: v for k, v in info.items() if k != "t0"}
        record.update(fields)
        record.update(tier=tier, kind=kind, chosen=None if move is None else move.gtp(), secs=time.time() - info["t0"])
        self.last_decision_info = record
        self._veil_state()["ledger"].append((record.get("depth"), record.get("best"), record["chosen"], kind))
        self._log("Decision: " + veil_decision_record(**record))
        return result

    def _veil_violation(self, chosen, kind, bounds):
        """不変条件違反（S19）。ERROR ログを出して最善手。"""
        self.game.katrain.log(
            f"[{type(self).__name__}] Invariant violated: chosen={chosen} kind={kind} bounds={bounds} -> best move",
            OUTPUT_ERROR,
        )
        return self._best_move(f"{self.LABEL}: invariant check failed, playing best move.")

    def _veil_candidates(self, cands, player):
        """通常解析の候補を `parity9_build_candidates` の {"gtp", "loss", "visits", "wr"} の列に（S10・S8 共通）。"""
        candidates, _n_searched = parity9_build_candidates(cands, player=player, min_visits=ENIGMA9_POOL_MIN_VISITS)
        return candidates

    def _veil_parent_hp(self, info):
        """親局面の humanSL（9段・8visits）を1本撃ち info["queries"] を数える（S11・S8 共通）。失敗なら None。"""
        stage_hp = self._run_query(
            "parent hp",
            include_policy=True,
            ownership=False,
            visits=ENIGMA9_HP_CHILD_VISITS,
            extra_settings={"humanSLProfile": ENIGMA9_HUMAN_PROFILE, "ignorePreRootHistory": False},
        )
        info["queries"] += 1
        return stage_hp

    def _veil_dominant(self, best_hp):
        """明らかな一手（最善手の humanPolicy >= dominant_hp）か（S12・S8 共通）。"""
        return best_hp >= float(self._setting("dominant_hp"))

    def _veil_floor(self, human_policy, dominant):
        """自然さの床（盤上の第一感と設定値を `veil_natural_floor` に渡す。S12・S8 共通）。"""
        return veil_natural_floor(
            mimic_hp_top(human_policy, self.game.board_size),
            float(self._setting("min_human_policy")),
            float(self._setting("natural_ratio")),
            dominant,
        )

    def _veil_terminal_commit(self, pick, best_gtp, cands, lead, drift_cap, fields):
        """終局帯で最善手以外を打つ前の確定（S8 の (c) 入れ替え・(d) 締めの手で共通）。

        pick は `veil_terminal_swap` の返り値。不変条件（生の loss <= 終局帯の上限）に違反すれば ERROR ログ＋最善手の
        (result, "failsafe", "best", fields) を返す。通れば、接戦の累計上限が効くとき（`veil_terminal_capped`）だけ
        max(0, 生の loss) を close_drift に足して None。
        """
        bounds = {"raw": pick["loss"], "limit": veil_terminal_limit(lead)}
        if not veil_invariant_ok(pick["gtp"], best_gtp, {d["move"] for d in cands}, "terminal", bounds):
            return (
                self._veil_violation(pick["gtp"], "terminal", bounds),
                "failsafe", "best", {**fields, "why": "invariant"},
            )
        if veil_terminal_capped(lead, drift_cap):
            self._veil_state()["close_drift"] += max(0.0, pick["loss"])
        return None

    def _veil_terminal(self, cands, player, best_gtp, lead, u, info):
        """S7（相手の直前パス）と S8（終局帯）。該当すれば (result, tier, kind, fields)、しなければ None。"""
        pass_loss = enigma9_pass_loss(cands)
        # ---- S7 相手の直前パス: pass_loss の値に関係なく基底の終局処理（外しには進まない）----
        # pass_loss < 0.5 なら即パス、そうでなければ ownership の Probe を1本撃ち、決着ならパス・未決着なら最善手
        # （中国ルールで死石が残って pass が大損に出る終局でも外さない＝game_20260828_065952 の回帰防止）
        if self.cn.move is not None and self.cn.move.is_pass:
            cheap_pass = pass_loss is not None and pass_loss < _AREA_PASS_MARGIN
            info["queries"] += 0 if cheap_pass else 1
            result = self._terminal_band_move(cands, player)
            if result is not None:
                kind = "pass" if result[0].is_pass else "best"
                return result, "terminal", kind, {"why": "opp_pass", "pass_loss": pass_loss}
        if pass_loss is None or pass_loss >= _AREA_PASS_MARGIN:
            return None
        # ---- S8 終局帯（盤上に 0.5 目以上の手が無い）----
        stage_hp = self._veil_parent_hp(info)
        board_size = self.game.board_size
        human_policy = (stage_hp or {}).get("humanPolicy")
        human_top = enigma9_human_top(human_policy, board_size)
        fields = {"why": "terminal", "pass_loss": pass_loss}
        if human_top is None:
            self._log(f"Terminal: pass loses {pass_loss:.2f} but humanSL unavailable -> best move")
            return (
                self._best_move(f"{self.LABEL}: game is nearly over, humanSL unavailable, playing best move."),
                "failsafe", "best", {**fields, "why": "no_hp"},
            )
        top_gtp, top_hp, pass_hp = human_top
        hp_of = enigma9_hp_lookup(human_policy, board_size)
        best_hp = hp_of(best_gtp)
        dominant = self._veil_dominant(best_hp)
        floor = self._veil_floor(human_policy, dominant)
        fields.update(best_hp=best_hp, dominant=dominant)
        # (b) 9段が pass を最上位に置き、pass の損失も margin 未満 → パス
        if enigma9_terminal_pass(pass_loss, pass_hp, top_hp):
            self._log(f"Terminal: pass loses {pass_loss:.2f}, humanSL pass {pass_hp:.1%} >= {top_gtp} {top_hp:.1%} -> pass")
            return (
                (Move(None, player=player), f"{self.LABEL}: game is over (pass loses {pass_loss:.2f}), passing."),
                "terminal", "pass", fields,
            )
        # (c) ダメ詰めの順番入れ替え（レポート上の不一致）
        state = self._veil_state()
        drift_cap = float(self._setting("close_drift_cap"))
        candidates = self._veil_candidates(cands, player)
        limit = veil_terminal_limit(lead)
        swap = veil_terminal_swap(candidates, best_gtp, hp_of, floor, lead, dominant, u, state["close_drift"], drift_cap)
        if swap is not None:
            violation = self._veil_terminal_commit(swap, best_gtp, cands, lead, drift_cap, fields)
            if violation is not None:
                return violation
            self._log(f"Terminal swap: played {swap['gtp']} (raw {swap['loss']:.2f} <= {limit:.2f}, hp {swap['hp']:.3f})")
            return (
                (
                    Move.from_gtp(swap["gtp"], player=player),
                    f"{self.LABEL}: game is nearly over, filling {swap['gtp']} (loss {swap['loss']:.2f}) "
                    f"instead of {best_gtp}.",
                ),
                "terminal", "swap", {**fields, "raw": swap["loss"], "hp": swap["hp"]},
            )
        # (d) 9段の終局処理の手。最善手でなければ、その1手だけを (c) と同じ veil_terminal_swap に通す（明らかな一手の
        # ゲート・visits 下限・生の loss 上限・接戦の累計上限。自然さの床は 0＝9段の最上位は定義上自然）。
        # 通れば (c) と同じ確定（不変条件・累計）をして打ち、通らなければ why を terminal_finish_rejected にして (e)
        finish_loss = enigma9_terminal_move(top_gtp, cands)
        if finish_loss is not None and top_gtp != best_gtp:
            entry = [c for c in candidates if c["gtp"] == top_gtp]
            drift = state["close_drift"]
            finishing = veil_terminal_swap(entry, best_gtp, hp_of, 0.0, lead, dominant, u, drift, drift_cap)
            if finishing is None:
                self._log(
                    f"Terminal: finishing move {top_gtp} rejected by the swap conditions "
                    f"(visits {entry[0]['visits'] if entry else 0}, loss {finish_loss:.2f}, limit {limit:.2f}, "
                    f"hp {top_hp:.3f}, dominant {dominant}, u {u:.2f}, drift {drift:.2f}/{drift_cap:.2f})"
                )
                fields["why"] = "terminal_finish_rejected"
                finish_loss = None
            else:
                violation = self._veil_terminal_commit(finishing, best_gtp, cands, lead, drift_cap, fields)
                if violation is not None:
                    return violation
        if finish_loss is not None:
            kind = "best" if top_gtp == best_gtp else "finish"
            self._log(f"Terminal: humanSL top {top_gtp} {top_hp:.1%} (loss {finish_loss:.2f}) -> play it")
            return (
                (
                    Move.from_gtp(top_gtp, player=player),
                    f"{self.LABEL}: game is nearly over, playing the 9d finishing move {top_gtp} "
                    f"(loss {finish_loss:.2f}).",
                ),
                "terminal", kind, {**fields, "raw": finish_loss, "hp": top_hp},
            )
        # (e) 最善手
        self._log(f"Terminal: no cheap natural finishing move (limit {limit:.2f}) -> best move")
        return (
            self._best_move(f"{self.LABEL}: game is nearly over, playing best move."),
            "terminal", "best", fields,
        )

    def _veil_blunder_draw(self):
        """ON で資格のある手番に打つかの乱数（テストで差し替える）。"""
        return random.random()

    def _veil_blunder_probe(self, gtps, player):
        """失着の深い検証（spec §13.3 手順5）: 各手を1手進めた子局面のクリーン解析を VEIL_BLUNDER_VISITS で1バッチ撃ち、
        {gtp: analysis|None} を返す。_probe_children（クリーン 500v＋hp）を変えずに visits だけ深くするための別経路。

        全部を発行してから待つ（`_probe_children` と同じ方式）。エラーの手は None。"""
        engine = self.game.engines[self.cn.player]
        results = {}

        def start(gtp):
            def on_result(a, partial_result):
                if not partial_result:
                    results[gtp] = a

            def on_error(a):
                self.game.katrain.log(f"[{type(self).__name__}] blunder probe {gtp} error: {a}", OUTPUT_ERROR)
                results[gtp] = None

            engine.request_analysis(
                self.cn,
                callback=on_result,
                error_callback=on_error,
                priority=PRIORITY_EXTRA_AI_QUERY,
                next_move=Move.from_gtp(gtp, player=player),
                include_policy=False,
                visits=VEIL_BLUNDER_VISITS,
                extra_settings={"ignorePreRootHistory": False},
            )

        for gtp in gtps:
            start(gtp)
        while not all(gtp in results for gtp in gtps):
            self.raise_if_discarded()
            time.sleep(0.01)
            engine.check_alive(exception_if_dead=True)
        return {gtp: results.get(gtp) for gtp in gtps}

    def _veil_blunder(self, cands, player, best_gtp, lead, root_wr, in_yose, reserve, cap, info):
        """S9b 失着の層（spec §13.3）。返り値 (outcome, stage_hp, fetched)。

        outcome は打つときだけ (result, tier, kind, fields)、それ以外は None。stage_hp は親局面の humanSL（撃っていなければ
        None）、fetched はこの手番で親局面の humanSL を撃ったか（S11 が同じ手番で2回撃たないため）。
        mode 0 なら何もしない（クエリ 0 本・info に何も足さない）。関門（クエリ 0 本・`blunder = "gate"`）はヨセ・root 勝率が無い・
        blunder_max_loss <= cap（cap < vloss <= blunder_max_loss の手が定義上無い）・root 勝率 < VEIL_BLUNDER_MIN_WR・
        lead < reserve + VEIL_BLUNDER_MARGIN + cap・ON で今局の上限に達している、のどれかで止まる。"""
        mode = int(self._setting("blunder_mode"))
        if mode <= 0:
            return None, None, False
        state = self._veil_state()
        blunder_max = float(self._setting("blunder_max_loss"))
        # 関門（クエリ 0 本）: ヨセでなく、失着の上限が支払い上限を超え（以下なら cap < vloss <= blunder_max の手は無い）、
        # root 勝率と lead に失着の後も勝ちを残す余裕があり、ON なら今局の上限の内
        if (
            in_yose
            or blunder_max <= cap
            or root_wr is None
            or root_wr < VEIL_BLUNDER_MIN_WR
            or lead < reserve + VEIL_BLUNDER_MARGIN + cap
            or (mode >= 2 and state["blunders"] >= int(self._setting("blunder_per_game")))
        ):
            info["blunder"] = "gate"
            return None, None, False
        stage_hp = self._veil_parent_hp(info)
        if not stage_hp or "humanPolicy" not in stage_hp:
            info["blunder"] = "no_hp"
            return None, stage_hp, True
        hp_of = enigma9_hp_lookup(stage_hp["humanPolicy"], self.game.board_size)
        best_hp = hp_of(best_gtp)
        rows0 = veil_blunder_candidates(
            self._veil_candidates(cands, player), best_gtp, best_hp, hp_of,
            float(self._setting("blunder_hp_ratio")), cap, blunder_max,
        )
        if not rows0:
            info["blunder"] = "no_cand"
            return None, stage_hp, True
        # 深い検証（best + 候補を1バッチ）
        probes = self._veil_blunder_probe([best_gtp] + [c["gtp"] for c in rows0], player)
        info["queries"] += 1 + len(rows0)
        best_lead_after, _best_wr_after = enigma9_verified_metrics(probes.get(best_gtp), player)
        if best_lead_after is None:
            self._log("Blunder: best-move probe unavailable -> no blunder")
            info["blunder"] = "no_probe"
            return None, stage_hp, True
        ok_rows = []
        for c in rows0:
            lead_after, wr_after = enigma9_verified_metrics(probes.get(c["gtp"]), player)
            if lead_after is None:
                self._log(f"Blunder {c['gtp']}: probe incomplete -> dropped")
                continue
            row = {**c, "vloss": best_lead_after - lead_after, "lead_after": lead_after, "wr_after": wr_after}
            ok = veil_blunder_ok(row, cap, blunder_max, reserve, lead)
            wr_txt = "n/a" if wr_after is None else f"{wr_after:.1%}"
            self._log(
                f"Blunder {c['gtp']}: raw={c['loss']:.2f} vloss={row['vloss']:.2f} hp={c['hp']:.3f} wr={wr_txt} "
                f"lead_after={lead_after:.2f} ok={ok}"
            )
            if ok:
                ok_rows.append(row)
        pick = veil_blunder_pick(ok_rows)
        if pick is None:
            info["blunder"] = "rejected"
            return None, stage_hp, True
        gtp, vloss, hp = pick["gtp"], pick["vloss"], pick["hp"]
        fields = {
            "blunder_gtp": gtp, "blunder_vloss": vloss, "blunder_hp": hp, "blunder_best_hp": best_hp,
            "blunder_wr": pick["wr_after"], "blunder_lead_after": pick["lead_after"],
        }
        info.update(fields)
        summary = f"{gtp} (vloss {vloss:.2f}, hp {hp:.3f}, best hp {best_hp:.3f}) instead of {best_gtp}"
        # 影（mode 1）: 記録だけして通常の流れへ。今局の上限は数えない（頻度を測るため）
        if mode == 1:
            info["blunder"] = "shadow"
            self._log(f"Blunder shadow: {summary} -> not played (mode 1)")
            return None, stage_hp, True
        # ON（mode 2）: 資格のある手番のうち VEIL_BLUNDER_PROB の割合だけ打つ（打つ手番を読めなくする）
        draw = self._veil_blunder_draw()
        if draw >= VEIL_BLUNDER_PROB:
            info["blunder"] = "skipped"
            self._log(f"Blunder skipped: {summary} (draw {draw:.2f} >= {VEIL_BLUNDER_PROB:.2f})")
            return None, stage_hp, True
        bounds = {
            "vloss": vloss, "max_loss": blunder_max, "lead": lead, "reserve": reserve, "margin": VEIL_BLUNDER_MARGIN,
            "wr_after": pick["wr_after"], "min_wr": VEIL_BLUNDER_MIN_WR,
        }
        if not veil_invariant_ok(gtp, best_gtp, {d["move"] for d in cands}, "blunder", bounds):
            info["blunder"] = "invariant"
            return (
                (self._veil_violation(gtp, "blunder", bounds), "failsafe", "best", {"why": "invariant"}),
                stage_hp, True,
            )
        state["blunders"] += 1
        info["blunder"] = "played"
        self._log(f"Blunder: played {summary}")
        return (
            (
                (
                    Move.from_gtp(gtp, player=player),
                    f"{self.LABEL}: human-like blunder {gtp} (verified loss {vloss:.2f}, "
                    f"hp {hp:.1%} vs best {best_hp:.1%}) instead of {best_gtp}.",
                ),
                "blunder", "blunder", {**fields, "raw": pick["loss"], "vloss": vloss, "hp": hp},
            ),
            stage_hp, True,
        )

    def _veil_forced(self, cands, player, best_gtp, lead, root_wr, in_yose, u, info, why,
                     stage_hp=None, hp_fetched=False, probes=None):
        """最善手しか無い手番の外し（spec §14.3）。通常の流れが最善手で終わる出口（why = no_pool / no_natural /
        no_shortlist / none_qualified）の直前に呼ぶ。返り値は打つときだけ (result, tier, kind, fields)、それ以外は None
        （呼び出し側が元の why で最善手を打つ）。

        forced_mode 0 なら何もしない（クエリ 0 本・info に何も足さない）。関門（クエリ 0 本・`forced = "gate"`）は u <= 0・
        root 勝率が無いか forced_min_winrate 未満・cap_f = min(上限, lead − forced_min_lead) <= 0 のどれか（上限はヨセなら
        yose_max_loss、それ以外は forced_max_loss）。stage_hp / hp_fetched は S9b・S11 の親局面の humanSL（撃っていれば
        使う＝同じ手番で2回撃たない）、probes は S15 の子局面プローブ（同じ手は読み直さない）。"""
        mode = int(self._setting("forced_mode"))
        if mode <= 0:
            return None
        info["forced_from"] = why
        min_lead = float(self._setting("forced_min_lead"))
        min_wr = float(self._setting("forced_min_winrate"))
        max_loss = float(self._setting("yose_max_loss" if in_yose else "forced_max_loss"))
        cap_f = min(max_loss, lead - min_lead)
        if u <= 0 or root_wr is None or root_wr < min_wr - _VEIL_EPS or cap_f <= 0:
            info["forced"] = "gate"
            return None
        if not hp_fetched:
            stage_hp = self._veil_parent_hp(info)
        if not stage_hp or "humanPolicy" not in stage_hp:
            info["forced"] = "no_hp"
            return None
        human_policy = stage_hp["humanPolicy"]
        hp_of = enigma9_hp_lookup(human_policy, self.game.board_size)
        rows0 = veil_forced_candidates(
            self._veil_candidates(cands, player), best_gtp, hp_of, self._veil_floor(human_policy, False), cap_f
        )
        if not rows0:
            info["forced"] = "no_cand"
            return None
        probes = dict(probes or {})
        need = [g for g in [best_gtp] + [c["gtp"] for c in rows0] if not (probes.get(g) or {}).get("clean")]
        if need:
            fresh, _unused = self._probe_children(need, player, parent_hp=False)
            info["queries"] += 2 * len(need)
            probes.update(fresh)
        best_lead_after, _best_wr_after = enigma9_verified_metrics((probes.get(best_gtp) or {}).get("clean"), player)
        if best_lead_after is None:
            self._log("Forced: best-move probe unavailable -> best move")
            info["forced"] = "no_probe"
            return None
        trusted = self.VEIL_BOARD["trusted_visits"]
        ok_rows = []
        for c in rows0:
            lead_after, wr_after = enigma9_verified_metrics((probes.get(c["gtp"]) or {}).get("clean"), player)
            if lead_after is None:
                self._log(f"Forced {c['gtp']}: probe incomplete -> dropped")
                continue
            vloss = best_lead_after - lead_after
            cons = veil_cons_loss(vloss, c["loss"], c.get("visits", 0), trusted)
            row = {
                **c, "raw": c["loss"], "vloss": vloss, "cons": cons, "cost": max(0.0, cons),
                "lead_after": lead_after, "wr_after": wr_after,
            }
            ok = veil_forced_ok(row, max_loss, lead, min_lead, min_wr)
            wr_txt = "n/a" if wr_after is None else f"{wr_after:.1%}"
            self._log(
                f"Forced {c['gtp']}: raw={c['loss']:.2f} vloss={vloss:.2f} cost={row['cost']:.2f} hp={c['hp']:.3f} "
                f"wr={wr_txt} lead_after={lead_after:.2f} ok={ok}"
            )
            if ok:
                ok_rows.append(row)
        pick = veil_forced_pick(ok_rows)
        if pick is None:
            info["forced"] = "rejected"
            return None
        gtp = pick["gtp"]
        fields = {
            "forced_gtp": gtp, "forced_cost": pick["cost"], "forced_vloss": pick["vloss"], "forced_hp": pick["hp"],
            "forced_wr": pick["wr_after"], "forced_lead_after": pick["lead_after"],
        }
        info.update(fields)
        summary = f"{gtp} (cost {pick['cost']:.2f}, vloss {pick['vloss']:.2f}, hp {pick['hp']:.3f}) instead of {best_gtp}"
        # 影（mode 1）: 記録だけして最善手（元の why のまま）
        if mode == 1:
            info["forced"] = "shadow"
            self._log(f"Forced shadow: {summary} -> not played (mode 1)")
            return None
        bounds = {
            "cost": pick["cost"], "max_loss": max_loss, "lead": lead, "min_lead": min_lead,
            "wr_after": pick["wr_after"], "min_wr": min_wr,
        }
        if not veil_invariant_ok(gtp, best_gtp, {d["move"] for d in cands}, "forced", bounds):
            info["forced"] = "invariant"
            return self._veil_violation(gtp, "forced", bounds), "failsafe", "best", {"why": "invariant"}
        state = self._veil_state()
        state["forced"] = state.get("forced", 0) + 1  # 打ったときだけ作る（mode 0 の状態は今と同じ）
        info["forced"] = "played"
        self._log(f"Forced: played {summary}")
        return (
            (
                Move.from_gtp(gtp, player=player),
                f"{self.LABEL}: deviated to {gtp} on a best-only turn (verified loss {pick['vloss']:.2f}, "
                f"hp {pick['hp']:.1%}, lead after {pick['lead_after']:.1f}, winrate after {pick['wr_after']:.0%}) "
                f"instead of {best_gtp}.",
            ),
            "forced", "forced",
            {"raw": pick["raw"], "vloss": pick["vloss"], "cons": pick["cons"], "cost": pick["cost"], "hp": pick["hp"]},
        )

    def _veil_root_lead(self, cn, sign):
        """S5 と同じ、打つ側視点の root のリードと勝率（クエリ 0 本）。root の scoreLead が None ならどちらも None
        （S4b は None でも任せる・S5 は None なら最善手に落ちる。呼び出し側の判定はそのまま）。"""
        root = cn.analysis.get("root") or {}
        root_lead, root_wr = root.get("scoreLead"), root.get("winrate")
        lead = None if root_lead is None else root_lead * sign
        root_wr = None if root_wr is None else (root_wr if cn.next_player == "B" else 1.0 - root_wr)
        return lead, root_wr

    def _veil_open_delegate(self):
        """序盤の窓で手を任せる先（spec §15.3 手順5）を作って (戦略, 戦略キー) を返す。

        同じ盤サイズの難解＋の派生クラス（ponder を止めただけ）を、ユーザー設定の難解＋の節（`config("ai/<戦略キー>")` の
        写し。節が無ければ {}＝難解＋の既定値）で作る。作った直後に cn と query_generations を韜晦のものにする（韜晦が
        待った局面と世代をそのまま使う＝作る間に局面が動いても別の局面を読まない）。テストはこのメソッドをスタブに差し替える。
        """
        key = VEIL_OPEN_DELEGATES[self.BOARD_LEN]
        delegate = _VEIL_OPEN_CLASSES[self.BOARD_LEN](self.game, dict(self.game.katrain.config(f"ai/{key}") or {}))
        delegate.cn = self.cn
        delegate.query_generations = self.query_generations
        return delegate, key

    def _veil_open_index_or_none(self):
        """序盤の窓の中なら index、OFF・窓の外・判定できないときは None（`_veil_error` が S4b より前の例外の手番で使う。
        spec §15.3 手順8）。open_moves 0 なら root に触れない。記録のための判定なので例外は出さない。"""
        try:
            open_moves = int(self._setting("open_moves") or 0)
            if open_moves <= 0:
                return None
            index = veil_open_index(self.cn.depth, len(self.game.root.placements))
            return index if veil_open_window(index, open_moves) else None
        except Exception:  # noqa: BLE001 記録のための判定で着手と記録を止めない
            return None

    def _veil_open(self, player, sign, best_gtp, cand_gtps, p_match, info):
        """S4b 序盤の研究外し（spec §15.3）。窓の中で関門を通れば、手を同じ盤サイズの難解＋に任せる。任せた手番だけ
        (result, tier, kind, fields) を返し、それ以外は None（呼び出し側が S5 以降の通常の流れへ進む）。

        open_moves 0 なら何もしない（root に触れない・info に何も足さない＝今とビット同一）。窓の外も何も足さない。
        窓の中で関門（相手の直前パス・p_match <= VEIL_TARGET_FLOOR）に止まった手番は open = "gate" と open_index だけ
        足して None。任せた手番は tier opening・kind opening（best と違う手）/ best で、open・open_index・open_src・
        open_in_cands・open_secs・open_thoughts と lead・root_wr（打つ側視点・None もありうる＝None でも任せる）を残す。
        手が None / pass なら ERROR ログ＋最善手（tier opening・kind best・why invariant・open = "invariant"）。通常解析の
        候補に無い手もそのまま打つ（難解と同じ）。
        難解＋の例外は S0 に任せる（`_veil_error` が open_index を残す）。戻った後は例外でも board_watch_probe_warm を
        False に戻す。窓の中では韜晦の他の層（失着・forced・即決・罠・終局帯の入れ替え）は動かない。"""
        open_moves = int(self._setting("open_moves") or 0)
        if open_moves <= 0:
            return None
        cn = self.cn
        index = veil_open_index(cn.depth, len(self.game.root.placements))
        if not veil_open_window(index, open_moves):
            return None
        self._veil_open_at = index
        info["open_index"] = index
        opp_passed = cn.move is not None and cn.move.is_pass
        if opp_passed or p_match <= VEIL_TARGET_FLOOR:
            info["open"] = "gate"
            reason = "the opponent passed" if opp_passed else f"p_match {p_match:.3f} <= {VEIL_TARGET_FLOOR:.2f}"
            self._log(f"Opening gate: index={index} < open_moves={open_moves} but {reason} -> normal flow")
            return None
        # 窓のリードの記録（S5 と同じ計算・クエリ 0 本。None でも任せる）
        info["lead"], info["root_wr"] = self._veil_root_lead(cn, sign)
        delegate, src = self._veil_open_delegate()
        info["open_src"] = src
        if bool(delegate._setting("aim_jigo")):  # spec §15.2: 設定は上書きしないが、持碁狙いは見えるようにする
            info["open_aim_jigo"] = True
            self._log(f"Opening: {src} has aim_jigo ON (draw-aiming window)")
        self._log(f"Opening: index={index} < open_moves={open_moves} -> delegating to {src} ({type(delegate).__name__})")
        started = time.time()
        try:
            move, thoughts = delegate.generate_move()
        finally:
            self.game.board_watch_probe_warm = False  # 難解＋が立てたままだと監視の先読みが Probe の温めを続ける
        info["open_secs"] = time.time() - started
        info["open_thoughts"] = str(thoughts or "")[:200]
        chosen = None if move is None else move.gtp()
        if not veil_open_ok(chosen):
            info["open"] = "invariant"
            self.game.katrain.log(
                f"[{type(self).__name__}] Opening: {src} returned {chosen!r} (not a move on the board) -> best move",
                OUTPUT_ERROR,
            )
            return (
                self._best_move(f"{self.LABEL}: the opening delegate returned no move, playing best move."),
                "opening", "best", {"why": "invariant"},
            )
        info["open"] = "played"
        info["open_in_cands"] = chosen in cand_gtps
        kind = "best" if chosen == best_gtp else "opening"
        if kind == "opening":
            state = self._veil_state()
            state["opening"] = state.get("opening", 0) + 1  # 打ったときだけ作る（OFF と窓の外の状態は今と同じ）
        what = "the best move" if kind == "best" else f"instead of {best_gtp}"
        self._log(
            f"Opening: {src} played {chosen} ({what}, in candidates: {info['open_in_cands']}, "
            f"{info['open_secs']:.1f}s)"
        )
        return (
            (move, f"[{self.LABEL}→{src} opening] {thoughts or ''}"),
            "opening", kind, {"why": "opening" if kind == "opening" else "opening_best"},
        )

    def _generate_move(self) -> Tuple[Move, str]:
        # ---- S0 ラッパー: 解析の破棄は上へ、それ以外の例外は最善手（ほかの出口と同じく Decision 行と ledger も残す）----
        t0 = time.time()
        self._veil_open_at = None  # S4b が窓の中の手番で番号を置く（例外の手番の記録 `_veil_error` が読む）
        try:
            return self._veil_move()
        except AnalysisDiscardedException:
            raise
        except Exception as e:  # noqa: BLE001 フェイルセーフ＝どんな例外でも最善手
            self.game.katrain.log(
                f"[{type(self).__name__}] error {type(e).__name__}: {e} -> best move", OUTPUT_ERROR
            )
            return self._veil_error(e, t0)

    def _veil_error(self, error, t0):
        """S0 の例外の手番: 最善手を打ち、ほかの出口と同じ `_veil_finish` で最小の記録を残す（tier failsafe・kind best・
        why exception と depth / player / best / chosen / error。序盤の窓の中の手番なら open_index も＝S4b が置いた
        `_veil_open_at`、まだ無ければ `_veil_open_index_or_none()`）。記録に失敗しても最善手は打つ（ERROR ログを足す）。"""
        result = self._best_move(f"{self.LABEL}: internal error, playing best move.")
        try:
            cn = self.cn
            cands = cn.candidate_moves
            info = {"depth": cn.depth, "player": cn.next_player, "best": cands[0]["move"] if cands else None, "t0": t0}
            open_at = getattr(self, "_veil_open_at", None)
            if open_at is None:  # S4b より前の例外（S1 の解析待ち・S4 の集計）でも窓の中かを記録する（spec §15.3 手順8）
                open_at = self._veil_open_index_or_none()
            if open_at is not None:
                info["open_index"] = open_at
            return self._veil_finish(result, info, "failsafe", "best", why="exception", error=repr(error))
        except Exception as e:  # noqa: BLE001 記録の失敗で着手を止めない
            self.game.katrain.log(
                f"[{type(self).__name__}] could not record the error turn: {type(e).__name__}: {e}", OUTPUT_ERROR
            )
            return result

    def _veil_move(self) -> Tuple[Move, str]:
        # ---- S1 前処理（クエリ0本）----
        t0 = time.time()
        self._cancel_ponder()  # 前に動いていた難解の ponder の後始末（走っていなければ何もしない）
        self.game.board_watch_probe_warm = False  # 難解が立てたままだと監視の先読みが Probe の温めを続ける
        self.wait_for_analysis()
        self.last_decision_info = {}
        state = self._veil_state()
        cn = self.cn
        player = cn.next_player
        sign = 1 if player == "B" else -1
        opponent = "W" if player == "B" else "B"
        info = {"depth": cn.depth, "player": player, "queries": 0, "t0": t0}

        def finish(result, tier, kind, **fields):
            return self._veil_finish(result, info, tier, kind, **fields)

        # ---- S2 盤サイズ ----
        side = self.BOARD_LEN
        if max(self.game.board_size) != side:
            self.game.katrain.log(
                f"[{type(self).__name__}] board size {self.game.board_size} is not {side}x{side}; "
                f"this mode is {side}x{side}-only, playing KataGo best move",
                OUTPUT_INFO,
            )
            return finish(
                self._best_move(f"{self.LABEL}: not a {side}x{side} board, playing best move."),
                "failsafe", "best", why="board",
            )

        # ---- S3 最善手（レポートと同じ candidate_moves[0]）----
        cands = cn.candidate_moves
        if not cands:
            return finish(self._best_move(f"{self.LABEL}: no candidate moves."), "failsafe", "best", why="no_cands")
        best_gtp = cands[0]["move"]
        info["best"] = best_gtp
        if best_gtp == "pass":
            return finish(self._best_move(f"{self.LABEL}: best move is pass, playing it."), "i", "best", why="pass")
        cand_gtps = {d["move"] for d in cands}

        # ---- S4 一致率（クエリ0本・レポートと同じ定義）----
        nodes = cn.nodes_from_root
        mine, n_mine, opp, n_opp = veil_tally(nodes, player)
        _mine_t, opp_trunc, _counted = parity9_match_tally(nodes, player)
        target = float(self._setting("target_rate"))
        p_match, u = veil_urgency(mine, n_mine, target)
        info.update(mine=mine, n=n_mine, opp=opp, n_opp=n_opp, opp_trunc=opp_trunc, p_match=p_match, T=target, u=u)
        self._log(
            f"Rate: mine={mine}/{n_mine} opp={opp}/{n_opp} opp_trunc={opp_trunc} "
            f"p_match={p_match:.3f} target={target:.2f} u={u:.2f}"
        )

        # ---- S4b 序盤の研究外し（spec §15.3。open_moves 0 なら何もしない＝root に触れず、記録も足さない）----
        opening = self._veil_open(player, sign, best_gtp, cand_gtps, p_match, info)
        if opening is not None:
            result, tier, kind, fields = opening
            return finish(result, tier, kind, **fields)

        # ---- S5 リード（打つ側視点）----
        lead, root_wr = self._veil_root_lead(cn, sign)
        if lead is None:
            self._log("Lead unavailable -> best move")
            return finish(
                self._best_move(f"{self.LABEL}: lead unavailable, playing best move."), "failsafe", "best", why="no_lead"
            )
        info.update(lead=lead, root_wr=root_wr)

        # ---- S6 ヨセ判定（sticky・クエリ0本。ownership が無ければ手数だけ）----
        board = self.VEIL_BOARD
        in_yose = bool(state["endgame"])
        if not in_yose and cn.depth >= board["endgame_move"]:
            ownership = cn.analysis.get("ownership")
            n_unsettled = None if ownership is None else sum(1 for o in ownership if abs(o) < PARITY9_UNSETTLED_ABS)
            if parity9_is_endgame(cn.depth, ownership, board["endgame_move"], board["unsettled_max"]):
                state["endgame"] = True
                in_yose = True
            info["unsettled"] = n_unsettled
            self._log(
                f"Endgame check: depth={cn.depth} thr={board['endgame_move']} unsettled={n_unsettled} "
                f"max={board['unsettled_max']} -> {'yose (sticky)' if in_yose else 'not yet'}"
            )
        info["in_yose"] = in_yose

        # ---- S7 / S8 相手の直前パス・終局帯 ----
        terminal = self._veil_terminal(cands, player, best_gtp, lead, u, info)
        if terminal is not None:
            result, tier, kind, fields = terminal
            return finish(result, tier, kind, **fields)

        # ---- S9 予算 ----
        reserve = float(self._setting("reserve"))
        f_eff = veil_free_limit(float(self._setting("free_loss")), lead, p_match)
        cap_phase = float(self._setting("yose_max_loss" if in_yose else "max_loss"))
        allowance, surplus = veil_allowance(lead, reserve, float(self._setting("spend_rate")), f_eff, cap_phase, u)
        info.update(reserve=reserve, F=f_eff, S=surplus, A_t=allowance, cap=cap_phase)
        self._log(
            f"Budget: lead={lead:.2f} reserve={reserve:.1f} S={surplus:.2f} F={f_eff:.2f} "
            f"cap={cap_phase:.2f} A_t={allowance:.2f} yose={in_yose}"
        )

        # ---- S9b 失着（spec §13。blunder_mode 0 なら何もしない）----
        blunder, stage_hp, hp_fetched = self._veil_blunder(
            cands, player, best_gtp, lead, root_wr, in_yose, reserve, cap_phase, info
        )
        if blunder is not None:
            result, tier, kind, fields = blunder
            return finish(result, tier, kind, **fields)

        # ---- S10 生の候補プール（クエリ0本）----
        trap_on = bool(self._setting("trap_mode"))
        candidates = self._veil_candidates(cands, player)
        pool0 = [c for c in candidates if c["gtp"] not in (best_gtp, "pass")]
        raw_cap = max(f_eff, allowance) + VEIL_RAW_MARGIN
        nat_pool = veil_prefilter(pool0, raw_cap)
        trap_pool = veil_prefilter(pool0, raw_cap + VEIL_TRAP_RAW_EXTRA) if trap_on else []
        if not nat_pool and not trap_pool:
            self._log(f"Tier i: no candidate within raw cap {raw_cap:.2f} -> best move")
            forced = self._veil_forced(
                cands, player, best_gtp, lead, root_wr, in_yose, u, info, "no_pool",
                stage_hp=stage_hp, hp_fetched=hp_fetched,
            )
            if forced is not None:
                result, tier_f, kind_f, fields = forced
                return finish(result, tier_f, kind_f, **fields)
            return finish(
                self._best_move(f"{self.LABEL}: only the best move is a candidate, playing it."),
                "i", "best", why="no_pool",
            )

        # ---- S11 親局面の humanSL（1本。S9b が撃っていればそれを使う＝同じ手番で2回撃たない）----
        if not hp_fetched:
            stage_hp = self._veil_parent_hp(info)
        if not stage_hp or "humanPolicy" not in stage_hp:
            self._log("HumanSL unavailable -> best move")
            return finish(
                self._best_move(f"{self.LABEL}: humanSL unavailable, playing best move."), "failsafe", "best", why="no_hp"
            )
        human_policy = stage_hp["humanPolicy"]
        hp_of = enigma9_hp_lookup(human_policy, self.game.board_size)
        best_hp = hp_of(best_gtp)
        info["best_hp"] = best_hp

        # ---- S12 段の判定と自然さ ----
        dominant = self._veil_dominant(best_hp)
        info["dominant"] = dominant
        if dominant and u <= 0:
            self._log(f"Tier ii closed: best {best_gtp} hp={best_hp:.3f} and rate at/below target -> best move")
            return finish(
                self._best_move(f"{self.LABEL}: the best move is the obvious human move (hp {best_hp:.1%}), playing it."),
                "ii", "best", why="dominant_closed",
            )
        tier = "ii" if dominant else "iii"
        dominant_max = float(self._setting("dominant_max_loss"))
        allowance2 = min(allowance, dominant_max) if dominant else allowance
        trap_cap = min(cap_phase, dominant_max) if dominant else cap_phase
        if dominant:  # 上限を絞るだけ（広げない）。自然用の足切りを掛け直す
            raw_cap = max(f_eff, allowance2) + VEIL_RAW_MARGIN
            nat_pool = veil_prefilter(pool0, raw_cap)
        info["A_t"] = allowance2
        floor = self._veil_floor(human_policy, dominant)
        naturals = [c for c in nat_pool if hp_of(c["gtp"]) >= floor]
        trap_cands = [c for c in trap_pool if hp_of(c["gtp"]) >= VEIL_TRAP_MIN_HP]
        self._log(
            f"Natural: tier={tier} floor={floor:.3f} best_hp={best_hp:.3f} raw_cap={raw_cap:.2f} "
            f"naturals={[c['gtp'] for c in naturals]} trap_cands={len(trap_cands)}"
        )
        if not naturals and not trap_cands:
            forced = self._veil_forced(
                cands, player, best_gtp, lead, root_wr, in_yose, u, info, "no_natural",
                stage_hp=stage_hp, hp_fetched=True,
            )
            if forced is not None:
                result, tier_f, kind_f, fields = forced
                return finish(result, tier_f, kind_f, **fields)
            return finish(
                self._best_move(f"{self.LABEL}: no natural alternative, playing best move."), "i", "best", why="no_natural"
            )

        # ---- S13 決着局面の即決（best と候補の2手だけプローブ）----
        slack = float(self._setting("cost_slack"))
        if root_wr is not None and root_wr >= VEIL_DECIDED_WR and lead >= reserve + VEIL_DECIDED_MARGIN and not dominant:
            quick = [
                {**c, "kind": "decided", "cost": max(0.0, c["loss"]), "hp": hp_of(c["gtp"]), "wr_after": c.get("wr")}
                for c in naturals
                if c["loss"] <= f_eff + _VEIL_EPS and c.get("visits", 0) >= board["trusted_visits"]
            ]
            pick = veil_choose(quick, slack, prefer_safe=False)
            if pick is not None:
                # 生の loss だけで打つと親局面の読み落としを打つ（2026-09-25・生 0.36 目 → 実損 16.3 目で持碁）
                probes, _unused = self._probe_children([best_gtp, pick["gtp"]], player, parent_hp=False)
                info["queries"] += 4  # クリーン＋hp × 2手
                best_lead_after, _ = enigma9_verified_metrics((probes.get(best_gtp) or {}).get("clean"), player)
                lead_after, wr_after = enigma9_verified_metrics((probes.get(pick["gtp"]) or {}).get("clean"), player)
                vloss = None if (best_lead_after is None or lead_after is None) else best_lead_after - lead_after
                vloss_txt = "n/a" if vloss is None else f"{vloss:.2f}"
                wr_txt = "n/a" if wr_after is None else f"{wr_after:.1%}"
                if veil_decided_verified_ok(vloss, wr_after, f_eff, lead, reserve, float(self._setting("min_winrate"))):
                    bounds = {"cost": pick["cost"], "f_eff": f_eff}
                    if not veil_invariant_ok(pick["gtp"], best_gtp, cand_gtps, "decided", bounds):
                        return finish(
                            self._veil_violation(pick["gtp"], "decided", bounds), "failsafe", "best", why="invariant"
                        )
                    self._log(
                        f"Decided: played {pick['gtp']} (raw {pick['loss']:.2f}, vloss {vloss_txt}, wr {wr_txt}, "
                        f"hp {pick['hp']:.3f}) after a 2-move probe"
                    )
                    return finish(
                        (
                            Move.from_gtp(pick["gtp"], player=player),
                            f"{self.LABEL}: decided position, near-free deviation to {pick['gtp']} "
                            f"(raw loss {pick['loss']:.2f}, verified loss {vloss:.2f}, hp {pick['hp']:.1%}) "
                            f"instead of {best_gtp}.",
                        ),
                        tier, "decided", raw=pick["loss"], cost=pick["cost"], hp=pick["hp"], vloss=vloss,
                        wr_after=wr_after,
                    )
                # 打たずに S14 以降の通常の流れへ（S15 は best を含めて改めてプローブする＝まれな経路なので再利用しない）
                self._log(
                    f"Decided: {pick['gtp']} rejected by the probe (raw {pick['loss']:.2f}, vloss {vloss_txt}, "
                    f"wr {wr_txt}) -> normal flow"
                )
                info["decided_rejected"] = pick["gtp"]
                # なぜ・どれだけで却下したか（ハーネスの集計用。None ありうる＝Decision 行では null）
                info["decided_vloss"] = vloss
                info["decided_wr"] = wr_after

        # ---- S14 検証する候補 ----
        band_cap = raw_cap if (u > 0 and surplus > 0) else f_eff + VEIL_RAW_MARGIN
        nat_short, trap_short = veil_shortlist(
            naturals, trap_cands, hp_of, band_cap, board["probe_hp"], board["probe_cheap"],
            VEIL_TRAP_PROBES if trap_on else 0,
        )
        shortlist = nat_short + trap_short
        if not shortlist:
            # 今の S10〜S14 の論理では naturals か trap_cands があれば shortlist は空にならない＝この出口は守りのためのコード
            forced = self._veil_forced(
                cands, player, best_gtp, lead, root_wr, in_yose, u, info, "no_shortlist",
                stage_hp=stage_hp, hp_fetched=True,
            )
            if forced is not None:
                result, tier_f, kind_f, fields = forced
                return finish(result, tier_f, kind_f, **fields)
            return finish(
                self._best_move(f"{self.LABEL}: no alternative in the passable band, playing best move."),
                tier, "best", why="no_shortlist",
            )

        # ---- S15 プローブ（best + 候補を1バッチ）----
        probes, _unused = self._probe_children([best_gtp] + [c["gtp"] for c in shortlist], player, parent_hp=False)
        info["queries"] += 2 * (1 + len(shortlist))
        best_probe = probes.get(best_gtp) or {}
        best_lead_after, best_wr_after = enigma9_verified_metrics(best_probe.get("clean"), player)
        if best_lead_after is None:
            self._log("Best-move probe unavailable -> best move")
            return finish(
                self._best_move(f"{self.LABEL}: best-move probe unavailable, playing best move."),
                "failsafe", "best", why="no_best_probe",
            )
        best_e, _best_find = self._veil_punish(best_probe, opponent)
        close = lead < reserve or best_wr_after is None or best_wr_after < VEIL_CLOSE_WR
        info["close"] = close
        drift_cap = float(self._setting("close_drift_cap"))
        ctx = VeilCtx(
            lead=lead,
            reserve=reserve,
            surplus=surplus,
            urgency=u,
            p_match=p_match,
            f_eff=f_eff,
            allowance=allowance2,
            trap_cap=trap_cap,
            min_winrate=float(self._setting("min_winrate")),
            free_wr_drop=float(self._setting("free_wr_drop")),
            in_yose=in_yose,
            close=close,
            close_drift=state["close_drift"],
            close_drift_cap=drift_cap,
            trap_min_delta_e=float(self._setting("trap_min_delta_e")),
        )

        # ---- S16 分類（自然枠は free / paid、罠は §7）----
        nat_gtps = {c["gtp"] for c in nat_short}
        plain, traps, shadow = [], [], []
        for c in shortlist:
            pr = probes.get(c["gtp"]) or {}
            lead_after, wr_after = enigma9_verified_metrics(pr.get("clean"), player)
            if lead_after is None:
                self._log(f"Probe incomplete for {c['gtp']} -> dropped")
                continue
            vloss = best_lead_after - lead_after
            wr_drop = None if (wr_after is None or best_wr_after is None) else best_wr_after - wr_after
            cons = veil_cons_loss(vloss, c["loss"], c.get("visits", 0), board["trusted_visits"])
            e_punish, find = self._veil_punish(pr, opponent)
            d_e = None if (e_punish is None or best_e is None) else e_punish - best_e
            row = {
                **c, "raw": c["loss"], "vloss": vloss, "cons": cons, "wr_after": wr_after, "wr_drop": wr_drop,
                "lead_after": lead_after, "hp": hp_of(c["gtp"]), "e": e_punish, "d_e": d_e, "find": find,
            }
            kind, cost = (None, max(0.0, cons))
            if c["gtp"] in nat_gtps:
                kind, cost = veil_classify(row, ctx)
                if kind:
                    plain.append({**row, "kind": kind, "cost": cost})
            trap_ok, price = veil_trap_ok(row, ctx)
            if trap_ok:
                (traps if trap_on else shadow).append({**row, "kind": "trap", "price": price, "cost": max(0.0, vloss)})
            wr_txt = "n/a" if wr_after is None else f"{wr_after:.1%}"
            de_txt = "n/a" if d_e is None else f"{d_e:+.2f}"
            self._log(
                f"Score {c['gtp']}: raw={c['loss']:.2f} vloss={vloss:.2f} cons={cons:.2f} wr={wr_txt} "
                f"hp={row['hp']:.3f} dE={de_txt} kind={kind or '-'} trap={'ok' if trap_ok else '-'}"
            )
        info["trap_shadow"] = len(shadow)

        # ---- S17 / S18 選択と罠の合流 ----
        plain_pick = veil_choose(plain, slack, prefer_safe=surplus > 0)
        chosen = veil_merge_trap(plain_pick, traps) if trap_on else plain_pick
        if chosen is None:
            self._log("No qualifying deviation -> best move")
            forced = self._veil_forced(
                cands, player, best_gtp, lead, root_wr, in_yose, u, info, "none_qualified",
                stage_hp=stage_hp, hp_fetched=True, probes=probes,
            )
            if forced is not None:
                result, tier_f, kind_f, fields = forced
                return finish(result, tier_f, kind_f, **fields)
            return finish(
                self._best_move(f"{self.LABEL}: no safe deviation, playing best move."), tier, "best", why="none_qualified"
            )

        # ---- S19 不変条件 ----
        kind = chosen["kind"]
        if kind == "free":
            bounds = {"cost": chosen["cost"], "f_eff": f_eff}
        elif kind == "paid":
            bounds = {"cost": chosen["cost"], "allowance": allowance2, "lead": lead, "reserve": reserve}
        else:
            bounds = {
                "price": chosen.get("price"), "allow": allowance2 if u > 0 else 0.0, "vloss": chosen.get("vloss"),
                "trap_cap": trap_cap, "lead": lead, "reserve": reserve,
            }
        if not veil_invariant_ok(chosen.get("gtp"), best_gtp, cand_gtps, kind, bounds):
            return finish(self._veil_violation(chosen.get("gtp"), kind, bounds), "failsafe", "best", why="invariant")

        # ---- S20 記録 ----
        if kind == "free" and close and drift_cap > 0:
            state["close_drift"] += max(0.0, chosen["vloss"])
        self._log(
            f"Deviate: played {chosen['gtp']} ({kind}, cost={chosen['cost']:.2f}, vloss={chosen['vloss']:.2f}, "
            f"hp={chosen['hp']:.3f}) instead of {best_gtp}"
        )
        return finish(
            (
                Move.from_gtp(chosen["gtp"], player=player),
                f"{self.LABEL}: deviated to {chosen['gtp']} ({kind}, verified loss {chosen['vloss']:.2f}, "
                f"hp {chosen['hp']:.1%}) instead of {best_gtp}; match rate {mine}/{n_mine}, target {target:.0%}.",
            ),
            tier, kind, raw=chosen["raw"], vloss=chosen["vloss"], cons=chosen["cons"], cost=chosen["cost"],
            hp=chosen["hp"], d_e=chosen.get("d_e"), E=chosen.get("e"), find_hp=chosen.get("find"),
            price=chosen.get("price"),
        )


@register_strategy(AI_VEIL_13)
class Veil13Strategy(Veil9Strategy):
    """13路専用「韜晦」戦略（Veil9Strategy の盤サイズ・設定キー・既定値差し替え版）。

    既定値は SETTING_DEFAULTS。13路は自己対局ハーネスの段階1b（2026-09-24）で選んだ loose（安全条件と他のキーは
    spec のまま、free_loss・spend_rate・max_loss・yose_max_loss・dominant_hp・dominant_max_loss・natural_ratio の
    7キーをゆるめた設定）で、一致率 42.4%（同じ run の spec の初期値は 49.0%。3 run の平均は 45.2% と 51.5%）。
    接戦の安全は段階3b で確かめた（20-0）。値と校正状況は docs/ai-reference/veil.md。sticky 状態は `game._veil_state["veil13"]`。
    """

    BOARD_LEN = 13
    KEY_PREFIX = "veil13"
    LABEL = "Veil13"
    SETTING_DEFAULTS = {
        "target_rate": 0.30,
        "reserve": 5.0,
        "min_winrate": 0.85,
        "free_loss": 0.4,
        "free_wr_drop": 0.03,
        "close_drift_cap": 0.0,
        "spend_rate": 1.0,
        "max_loss": 6.0,
        "yose_max_loss": 2.0,
        "dominant_hp": 1.01,
        "dominant_max_loss": 3.0,
        "min_human_policy": 0.05,
        "natural_ratio": 0.1,
        "cost_slack": 0.3,
        "trap_mode": False,
        "trap_min_delta_e": 0.5,
        "blunder_mode": 0,
        "blunder_max_loss": 10.0,
        "blunder_per_game": 1,
        "blunder_hp_ratio": 0.7,
        "forced_mode": 0,
        "forced_min_lead": 2.0,
        "forced_min_winrate": 0.70,
        "forced_max_loss": 10.0,
        "open_moves": 0,
    }
    VEIL_BOARD = {"endgame_move": 85, "unsettled_max": 16, "trusted_visits": 50, "probe_hp": 3, "probe_cheap": 2}


@register_strategy(AI_VEIL_19)
class Veil19Strategy(Veil9Strategy):
    """19路専用「韜晦」戦略（Veil9Strategy の盤サイズ・設定キー・既定値差し替え版・未校正）。

    1手の解析が重いので自然枠の安い順は 1 手（probe_hp 3 + probe_cheap 1）。sticky 状態は
    `game._veil_state["veil19"]`。
    """

    BOARD_LEN = 19
    KEY_PREFIX = "veil19"
    LABEL = "Veil19"
    SETTING_DEFAULTS = {
        "target_rate": 0.30,
        "reserve": 7.0,
        "min_winrate": 0.85,
        "free_loss": 0.3,
        "free_wr_drop": 0.03,
        "close_drift_cap": 0.0,
        "spend_rate": 0.5,
        "max_loss": 6.0,
        "yose_max_loss": 2.0,
        "dominant_hp": 0.8,
        "dominant_max_loss": 3.0,
        "min_human_policy": 0.05,
        "natural_ratio": 0.2,
        "cost_slack": 0.3,
        "trap_mode": False,
        "trap_min_delta_e": 0.7,
        "blunder_mode": 0,
        "blunder_max_loss": 15.0,
        "blunder_per_game": 1,
        "blunder_hp_ratio": 0.7,
        "forced_mode": 0,
        "forced_min_lead": 3.0,
        "forced_min_winrate": 0.70,
        "forced_max_loss": 15.0,
        "open_moves": 0,
    }
    VEIL_BOARD = {"endgame_move": 150, "unsettled_max": 36, "trusted_visits": 50, "probe_hp": 3, "probe_cheap": 1}


@register_strategy(AI_SCORELOSS)
class ScoreLossStrategy(AIStrategy):
    """ScoreLoss strategy - weights moves based on point loss"""
    
    def generate_move(self) -> Tuple[Move, str]:
        self.game.katrain.log(f"[ScoreLossStrategy] Starting move generation", OUTPUT_DEBUG)
        self.wait_for_analysis()
        
        candidate_moves = self.cn.candidate_moves
        self.game.katrain.log(f"[ScoreLossStrategy] Analysis found {len(candidate_moves)} candidate moves", OUTPUT_DEBUG)
        
        if not candidate_moves:
            self.game.katrain.log(f"[ScoreLossStrategy] No candidate moves found, will play pass", OUTPUT_DEBUG)
            return Move(is_pass=True, player=self.cn.next_player), "No candidate moves found, passing"
        
        top_cand = Move.from_gtp(candidate_moves[0]["move"], player=self.cn.next_player)
        self.game.katrain.log(f"[ScoreLossStrategy] Top engine move would be: {top_cand.gtp()}", OUTPUT_DEBUG)
        
        # Check if top move is pass
        if top_cand.is_pass:
            self.game.katrain.log(f"[ScoreLossStrategy] Top move is pass, so passing regardless of strategy", OUTPUT_DEBUG)
            return top_cand, "Top move is pass, so passing regardless of strategy."
        
        # Get strength parameter
        c = self.settings["strength"]
        self.game.katrain.log(f"[ScoreLossStrategy] Strength parameter: {c}", OUTPUT_DEBUG)
        
        # Calculate weights for moves based on point loss
        self.game.katrain.log(f"[ScoreLossStrategy] Calculating weights for candidate moves", OUTPUT_DEBUG)
        
        moves = []
        for i, d in enumerate(candidate_moves):
            move = Move.from_gtp(d["move"], player=self.cn.next_player)
            points_lost = d["pointsLost"]
            weight = math.exp(min(200, -c * max(0, points_lost)))
            
            self.game.katrain.log(f"[ScoreLossStrategy] Move {i+1}: {move.gtp()} - Points lost: {points_lost:.2f}, Weight: {weight:.6f}", OUTPUT_DEBUG)
            moves.append((points_lost, weight, move))
        
        # Select move based on weights
        self.game.katrain.log(f"[ScoreLossStrategy] Selecting move with weighted selection", OUTPUT_DEBUG)
        topmove = weighted_selection_without_replacement(moves, 1)[0]
        aimove = topmove[2]
        
        self.game.katrain.log(f"[ScoreLossStrategy] Selected move: {aimove.gtp()}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[ScoreLossStrategy] Selected move points lost: {topmove[0]:.2f}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[ScoreLossStrategy] Selected move weight: {topmove[1]:.6f}", OUTPUT_DEBUG)
        
        ai_thoughts = f"ScoreLoss strategy found {len(candidate_moves)} candidate moves (best {top_cand.gtp()}) and chose {aimove.gtp()} (weight {topmove[1]:.3f}, point loss {topmove[0]:.1f}) based on score weights."
        
        self.game.katrain.log(f"[ScoreLossStrategy] Final decision: {aimove.gtp()}", OUTPUT_DEBUG)
        return aimove, ai_thoughts

class OwnershipBaseStrategy(AIStrategy):
    """Base class for ownership-based strategies"""
    
    def settledness(self, d, player_sign, player):
        """Calculate settledness for Simple Ownership strategy"""
        ownership_sum = sum([abs(o) for o in d["ownership"] if player_sign * o > 0])
        self.game.katrain.log(f"[{self.strategy_name}] Calculating settledness for {player}, sign={player_sign}: {ownership_sum:.2f}", OUTPUT_DEBUG)
        return ownership_sum
    
    def is_attachment(self, move):
        """Check if a move is an attachment"""
        if move.is_pass:
            return False
            
        stones_with_player = {(*s.coords, s.player) for s in self.game.stones}
        
        attach_opponent_stones = sum(
            (move.coords[0] + dx, move.coords[1] + dy, self.cn.player) in stones_with_player
            for dx in [-1, 0, 1]
            for dy in [-1, 0, 1]
            if abs(dx) + abs(dy) == 1
        )
        
        nearby_own_stones = sum(
            (move.coords[0] + dx, move.coords[1] + dy, self.cn.next_player) in stones_with_player
            for dx in [-2, 0, 1, 2]
            for dy in [-2 - 1, 0, 1, 2]
            if abs(dx) + abs(dy) <= 2  # allows clamps/jumps
        )
        
        is_attach = attach_opponent_stones >= 1 and nearby_own_stones == 0
        self.game.katrain.log(f"[{self.strategy_name}] Is move {move.gtp()} an attachment? {is_attach} (opponent stones: {attach_opponent_stones}, own stones: {nearby_own_stones})", OUTPUT_DEBUG)
        return is_attach
    
    def is_tenuki(self, move):
        """Check if a move is a tenuki (far from previous moves)"""
        if move.is_pass:
            return False
            
        result = not any(
            not node
            or not node.move
            or node.move.is_pass
            or max(abs(last_c - cand_c) for last_c, cand_c in zip(node.move.coords, move.coords)) < 5
            for node in [self.cn, self.cn.parent]
        )
        
        distances = []
        for node in [self.cn, self.cn.parent]:
            if node and node.move and not node.move.is_pass:
                dist = max(abs(last_c - cand_c) for last_c, cand_c in zip(node.move.coords, move.coords))
                distances.append(dist)
                
        if distances:
            self.game.katrain.log(f"[{self.strategy_name}] Is move {move.gtp()} a tenuki? {result} (distances: {distances})", OUTPUT_DEBUG)
        else:
            self.game.katrain.log(f"[{self.strategy_name}] Is move {move.gtp()} a tenuki? {result} (no valid previous moves)", OUTPUT_DEBUG)
            
        return result
    
    def get_moves_with_settledness(self):
        """Get moves with ownership and settledness information"""
        self.game.katrain.log(f"[{self.strategy_name}] Getting moves with settledness information", OUTPUT_DEBUG)
        
        next_player_sign = self.cn.player_sign(self.cn.next_player)
        candidate_moves = self.cn.candidate_moves
        
        self.game.katrain.log(f"[{self.strategy_name}] Processing {len(candidate_moves)} candidate moves", OUTPUT_DEBUG)
        self.game.katrain.log(f"[{self.strategy_name}] Settings: max_points_lost={self.settings['max_points_lost']}, min_visits={self.settings.get('min_visits', 1)}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[{self.strategy_name}] Penalties: attach={self.settings['attach_penalty']}, tenuki={self.settings['tenuki_penalty']}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[{self.strategy_name}] Weights: settled={self.settings['settled_weight']}, opponent_fac={self.settings['opponent_fac']}", OUTPUT_DEBUG)
        
        moves_data = []
        for d in candidate_moves:
            # Check basic filtering conditions
            if "pointsLost" not in d:
                self.game.katrain.log(f"[{self.strategy_name}] Move {d['move']} has no pointsLost, skipping", OUTPUT_DEBUG)
                continue
                
            if d["pointsLost"] >= self.settings["max_points_lost"]:
                self.game.katrain.log(f"[{self.strategy_name}] Move {d['move']} has pointsLost={d['pointsLost']}, which exceeds max_points_lost={self.settings['max_points_lost']}, skipping", OUTPUT_DEBUG)
                continue
                
            if "ownership" not in d:
                self.game.katrain.log(f"[{self.strategy_name}] Move {d['move']} has no ownership data, skipping", OUTPUT_DEBUG)
                continue
                
            if not (d["order"] <= 1 or d["visits"] >= self.settings.get("min_visits", 1)):
                self.game.katrain.log(f"[{self.strategy_name}] Move {d['move']} has order={d['order']} and visits={d.get('visits', 'N/A')}, doesn't meet criteria, skipping", OUTPUT_DEBUG)
                continue
            
            move = Move.from_gtp(d["move"], player=self.cn.next_player)
            if move.is_pass and d["pointsLost"] > 0.75:
                self.game.katrain.log(f"[{self.strategy_name}] Move {move.gtp()} is pass with high point loss ({d['pointsLost']}), skipping", OUTPUT_DEBUG)
                continue
            
            # Calculate metrics
            own_settledness = self.settledness(d, next_player_sign, self.cn.next_player)
            opp_settledness = self.settledness(d, -next_player_sign, self.cn.player)
            is_attach = self.is_attachment(move)
            is_tenuki = self.is_tenuki(move)
            
            # Calculate total score for sorting
            score = (d["pointsLost"] 
                    + self.settings["attach_penalty"] * is_attach 
                    + self.settings["tenuki_penalty"] * is_tenuki
                    - self.settings["settled_weight"] * (own_settledness + self.settings["opponent_fac"] * opp_settledness))
            
            self.game.katrain.log(f"[{self.strategy_name}] Move {move.gtp()}: points_lost={d['pointsLost']:.2f}, own_settled={own_settledness:.2f}, opp_settled={opp_settledness:.2f}, attach={is_attach}, tenuki={is_tenuki}, score={score:.2f}", OUTPUT_DEBUG)
            
            moves_data.append((
                move,
                own_settledness,
                opp_settledness,
                is_attach,
                is_tenuki,
                d,
                score  # Store the score for debugging
            ))
        
        # Sort moves by score
        sorted_moves = sorted(
            moves_data,
            key=lambda t: t[6]  # Sort by the precalculated score
        )
        
        self.game.katrain.log(f"[{self.strategy_name}] Found {len(sorted_moves)} valid moves with settledness data", OUTPUT_DEBUG)
        if sorted_moves:
            self.game.katrain.log(f"[{self.strategy_name}] Top move after sorting: {sorted_moves[0][0].gtp()} with score {sorted_moves[0][6]:.2f}", OUTPUT_DEBUG)
        
        # Return all data except the score which was just for debugging
        return [(move, own_settled, opp_settled, is_attach, is_tenuki, d) for move, own_settled, opp_settled, is_attach, is_tenuki, d, _ in sorted_moves]

@register_strategy(AI_SIMPLE_OWNERSHIP)
class SimpleOwnershipStrategy(OwnershipBaseStrategy):
    """Simple Ownership strategy - weights moves based on territory control"""
    
    def generate_move(self) -> Tuple[Move, str]:
        self.game.katrain.log(f"[SimpleOwnershipStrategy] Starting move generation", OUTPUT_DEBUG)
        self.wait_for_analysis()
        
        candidate_moves = self.cn.candidate_moves
        self.game.katrain.log(f"[SimpleOwnershipStrategy] Analysis found {len(candidate_moves)} candidate moves", OUTPUT_DEBUG)
        
        if not candidate_moves:
            self.game.katrain.log(f"[SimpleOwnershipStrategy] No candidate moves found, will play pass", OUTPUT_DEBUG)
            return Move(is_pass=True, player=self.cn.next_player), "No candidate moves found, passing"
        
        top_cand = Move.from_gtp(candidate_moves[0]["move"], player=self.cn.next_player)
        self.game.katrain.log(f"[SimpleOwnershipStrategy] Top engine move would be: {top_cand.gtp()}", OUTPUT_DEBUG)
        
        # Check if top move is pass
        if top_cand.is_pass:
            self.game.katrain.log(f"[SimpleOwnershipStrategy] Top move is pass, so passing regardless of strategy", OUTPUT_DEBUG)
            return top_cand, "Top move is pass, so passing regardless of strategy."
        
        # Get moves sorted by settledness criteria
        self.game.katrain.log(f"[SimpleOwnershipStrategy] Getting moves with settledness info", OUTPUT_DEBUG)
        moves_with_settledness = self.get_moves_with_settledness()
        
        if moves_with_settledness:
            self.game.katrain.log(f"[SimpleOwnershipStrategy] Found {len(moves_with_settledness)} moves with settledness info", OUTPUT_DEBUG)
            
            # Log top 5 candidates in detail
            self.game.katrain.log(f"[SimpleOwnershipStrategy] Top 5 candidates:", OUTPUT_DEBUG)
            for i, (move, settled, oppsettled, isattach, istenuki, d) in enumerate(moves_with_settledness[:5]):
                self.game.katrain.log(f"[SimpleOwnershipStrategy] #{i+1}: {move.gtp()} - pt_lost: {d['pointsLost']:.1f}, visits: {d.get('visits', 'N/A')}, settledness: {settled:.1f}, opp_settled: {oppsettled:.1f}, attach: {isattach}, tenuki: {istenuki}", OUTPUT_DEBUG)
            
            # Format candidate moves for ai_thoughts
            cands = [
                f"{move.gtp()} ({d['pointsLost']:.1f} pt lost, {d.get('visits', 'N/A')} visits, {settled:.1f} settledness, {oppsettled:.1f} opponent settledness{', attachment' if isattach else ''}{', tenuki' if istenuki else ''})"
                for move, settled, oppsettled, isattach, istenuki, d in moves_with_settledness[:5]
            ]
            
            ai_thoughts = f"{AI_SIMPLE_OWNERSHIP} strategy. Top 5 Candidates {', '.join(cands)} "
            aimove = moves_with_settledness[0][0]
            
            self.game.katrain.log(f"[SimpleOwnershipStrategy] Selected move: {aimove.gtp()}", OUTPUT_DEBUG)
        else:
            error_msg = "No moves found - are you using an older KataGo with no per-move ownership info?"
            self.game.katrain.log(f"[SimpleOwnershipStrategy] Error: {error_msg}", OUTPUT_ERROR)
            raise Exception(error_msg)
        
        self.game.katrain.log(f"[SimpleOwnershipStrategy] Final decision: {aimove.gtp()}", OUTPUT_DEBUG)
        return aimove, ai_thoughts

@register_strategy(AI_SETTLE_STONES)
class SettleStonesStrategy(OwnershipBaseStrategy):
    """Settle Stones strategy - focuses on settled stones"""
    
    def settledness(self, d, player_sign, player):
        """Calculate settledness for Settle Stones strategy"""
        board_size_x, board_size_y = self.game.board_size
        ownership_grid = var_to_grid(d["ownership"], (board_size_x, board_size_y))
        
        # Sum the absolute ownership values of existing stones
        stone_ownership_values = [abs(ownership_grid[s.coords[0]][s.coords[1]]) for s in self.game.stones if s.player == player]
        total_settledness = sum(stone_ownership_values)
        
        self.game.katrain.log(f"[SettleStonesStrategy] Calculating settledness for {player}, sign={player_sign}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[SettleStonesStrategy] Number of stones considered: {len(stone_ownership_values)}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[SettleStonesStrategy] Total settledness: {total_settledness:.2f}", OUTPUT_DEBUG)
        
        if stone_ownership_values:
            self.game.katrain.log(f"[SettleStonesStrategy] Min stone ownership: {min(stone_ownership_values):.2f}", OUTPUT_DEBUG)
            self.game.katrain.log(f"[SettleStonesStrategy] Max stone ownership: {max(stone_ownership_values):.2f}", OUTPUT_DEBUG)
            self.game.katrain.log(f"[SettleStonesStrategy] Avg stone ownership: {total_settledness / len(stone_ownership_values):.2f}", OUTPUT_DEBUG)
        
        return total_settledness
    
    def generate_move(self) -> Tuple[Move, str]:
        self.game.katrain.log(f"[SettleStonesStrategy] Starting move generation", OUTPUT_DEBUG)
        self.wait_for_analysis()
        
        candidate_moves = self.cn.candidate_moves
        self.game.katrain.log(f"[SettleStonesStrategy] Analysis found {len(candidate_moves)} candidate moves", OUTPUT_DEBUG)
        
        if not candidate_moves:
            self.game.katrain.log(f"[SettleStonesStrategy] No candidate moves found, will play pass", OUTPUT_DEBUG)
            return Move(is_pass=True, player=self.cn.next_player), "No candidate moves found, passing"
        
        top_cand = Move.from_gtp(candidate_moves[0]["move"], player=self.cn.next_player)
        self.game.katrain.log(f"[SettleStonesStrategy] Top engine move would be: {top_cand.gtp()}", OUTPUT_DEBUG)
        
        # Check if top move is pass
        if top_cand.is_pass:
            self.game.katrain.log(f"[SettleStonesStrategy] Top move is pass, so passing regardless of strategy", OUTPUT_DEBUG)
            return top_cand, "Top move is pass, so passing regardless of strategy."
        
        # Log the number of stones on the board
        black_stones = sum(1 for s in self.game.stones if s.player == "B")
        white_stones = sum(1 for s in self.game.stones if s.player == "W")
        self.game.katrain.log(f"[SettleStonesStrategy] Stones on board: B={black_stones}, W={white_stones}", OUTPUT_DEBUG)
        
        # Get moves sorted by settledness criteria
        self.game.katrain.log(f"[SettleStonesStrategy] Getting moves with settledness info", OUTPUT_DEBUG)
        moves_with_settledness = self.get_moves_with_settledness()
        
        if moves_with_settledness:
            self.game.katrain.log(f"[SettleStonesStrategy] Found {len(moves_with_settledness)} moves with settledness info", OUTPUT_DEBUG)
            
            # Log top 5 candidates in detail
            self.game.katrain.log(f"[SettleStonesStrategy] Top 5 candidates:", OUTPUT_DEBUG)
            for i, (move, settled, oppsettled, isattach, istenuki, d) in enumerate(moves_with_settledness[:5]):
                self.game.katrain.log(f"[SettleStonesStrategy] #{i+1}: {move.gtp()} - pt_lost: {d['pointsLost']:.1f}, visits: {d.get('visits', 'N/A')}, settledness: {settled:.1f}, opp_settled: {oppsettled:.1f}, attach: {isattach}, tenuki: {istenuki}", OUTPUT_DEBUG)
            
            # Format candidate moves for ai_thoughts
            cands = [
                f"{move.gtp()} ({d['pointsLost']:.1f} pt lost, {d.get('visits', 'N/A')} visits, {settled:.1f} settledness, {oppsettled:.1f} opponent settledness{', attachment' if isattach else ''}{', tenuki' if istenuki else ''})"
                for move, settled, oppsettled, isattach, istenuki, d in moves_with_settledness[:5]
            ]
            
            ai_thoughts = f"{AI_SETTLE_STONES} strategy. Top 5 Candidates {', '.join(cands)} "
            aimove = moves_with_settledness[0][0]
            
            self.game.katrain.log(f"[SettleStonesStrategy] Selected move: {aimove.gtp()}", OUTPUT_DEBUG)
        else:
            error_msg = "No moves found - are you using an older KataGo with no per-move ownership info?"
            self.game.katrain.log(f"[SettleStonesStrategy] Error: {error_msg}", OUTPUT_ERROR)
            raise Exception(error_msg)
        
        self.game.katrain.log(f"[SettleStonesStrategy] Final decision: {aimove.gtp()}", OUTPUT_DEBUG)
        return aimove, ai_thoughts


def tsumego_gain_stones(stones, region_of_interest):
    """gain の集計対象になる石座標。リージョンがあれば枠外の石を落とす。

    枠は「リージョン外を守り側の代償地帯 defense_area と攻め方の地に配る」設計
    （`tsumego_frame.put_outside`）で、その境目は未決着のまま残る。つまり枠外の石の
    ownership は詰碁の成否と**逆相関する counterweight** になっており、gain に混ぜると
    符号が反転する。実測 2026-07-30（13路 case D、正解 A4 を捨てて C3 で白を生かした局面）:

        リージョン内 5石  −9.65（正しく「白が生還した」と出ている）
        枠外の境目 6石   +11.6
        合計             +2.90 ← 候補中最大になり誤答手が選ばれた

    枠内に残る枠石（壁）は堅く生きているので ownership が動かず、集計に混ぜても害はない。
    """
    if not region_of_interest:
        return list(stones)  # 枠なしモード等: 従来どおり全石で集計する
    xmin, xmax, ymin, ymax = region_of_interest
    return [(x, y) for x, y in stones if xmin <= x <= xmax and ymin <= y <= ymax]


def tsumego_ownership_gain(root_ownership, move_ownership, stones, board_size, player_sign):
    """渡された石について、手番側から見て有利な向きの ownership 変化量を合計する。

    石ごとに合計するので大きい連の死活ほど重く効く。石の無い点は数えないので、
    空き地の手は gain がほぼ 0 になり自動的に沈む。集計範囲は `tsumego_gain_stones` が決める。
    """
    root_grid = var_to_grid(root_ownership, board_size)
    move_grid = var_to_grid(move_ownership, board_size)
    return sum(player_sign * (move_grid[y][x] - root_grid[y][x]) for x, y in stones)


def tsumego_absolute_ownership(ownership, stones, board_size, player_sign):
    """渡された石の ownership を手番側視点で合計する（root 差分を取らない絶対値）。

    別々のクエリで測った局面同士を比べるときは gain（root 差分）を使えない。root ownership は
    「その探索の平均」なので基準が揃わないため。同深さで測り直した子局面の比較にはこちらを使う。
    """
    grid = var_to_grid(ownership, board_size)
    return sum(player_sign * grid[y][x] for x, y in stones)


# gain は1本の root 探索の movesOwnership から取るため、候補ごとに探索の深さが違う。探索が浅い
# 候補ほど ownership が未決着側へドリフトし、root が飽和している局面では**片側ノイズ**になる。
# 実測 2026-07-30（13路右上 case F。正解 N8 に対し AI は N7 を選び白が生きた）:
#
#   N8(正解) 780-890visits  ptLost -0.60〜-0.79  gain -0.45〜-0.55  → 8000v(2565visits) で -0.04
#   N7(誤答) 214-307visits  ptLost +1.35〜+1.60  gain +2.70〜+9.10  → 8000v( 637visits) で +0.06
#   N6       89- 90visits   ptLost +1.44         gain +11.06〜+11.98 → 8000v( 502visits) で +0.66
#
# visits を与えると gain が消える＝死活の信号ではない。ノイズ幅（+12）は spec が想定した
# ±0.03 の 400 倍で、case B / C の実信号 1.16 / 3.20 も飲み込むので gain_epsilon では止まらず、
# min_visits=10 も無力（N7 は 214-307visits）。そこで「目数最善手を gain で覆せるのは、その手と
# 探索の深さが比較できる候補だけ」に絞る。実測の比は N7 0.31-0.34 / N6 0.11 に対し case D の
# 正解 A4 は 1.00 なので、0.5 で誤答だけを落とせる
TSUMEGO_GAIN_MIN_VISIT_RATIO = 0.5

# 目数最善手を覆す判断が出たときに両者を測り直す visits と、採用に要求する ownership 差。
# 同深さでも ±0.3 程度は動く（実測 case F: N8 -26.60 / N6 -26.84 / M7 -26.89 / N7 -26.91）
TSUMEGO_GAIN_VERIFY_VISITS = 800
TSUMEGO_GAIN_VERIFY_MARGIN = 0.3

# gain 同着（gain_epsilon 内）の目数タイブレークで、この幅以内の目数差は同着とみなし
# visits 最多の手（KataGo の principal variation）を採る。実測 case J (2026-07-30):
# 正解 N10(v1175 pt-0.05) と別解 N11(v616 pt-0.07) が 0.02 目差で並び、目数タイブレークが
# ノイズで N11 を選んでアプリの解答樹に無い別解を打った（N11 も白を殺せている＝8000visits
# でも分離不能、同深さ検証も差 0.05 で無力）。アプリの解答樹の本線は KataGo の本命手と
# 一致しやすい（case J の正解10手はすべて visits 最多手）。0.25 はノイズ（〜0.07）と
# 目数タイブレークが守るべき最小の実信号（2026-07-29 の C12/D12 = 0.64 目差）の中間
TSUMEGO_POINTS_EPSILON = 0.25


def tsumego_override_confirmed(challenger_value, score_best_value, margin):
    """同深さで測り直した対象石 ownership が、目数最善手を覆す判断を裏づけているか。

    実測 case F: 挑戦者 N7 は -26.91 で目数最善 N8 の -26.60 に負ける（差 -0.31）ので却下。
    一方 gain が本物のケース（case B / C の実信号 1.16 / 3.20）はこの margin を余裕で超える。
    """
    return challenger_value > score_best_value + margin


# コウ判定の上限（解析1本ずつ増えるため）と、通常最善手を上回ったと見なす目数マージン
_TSUMEGO_KO_MAX_CANDIDATES = 3
TSUMEGO_KO_MARGIN = 5.0
_TSUMEGO_KO_MAX_ATARI_STONES = 6  # 打った石以外に調べる自分の1子アタリの数


# 枠は「成功した側が offence_to_win(5)目勝ち」に調整されるので、手番側から見たスコアの
# 符号がそのまま成否になる。境界は 0（攻める詰碁・生きる詰碁のどちらでも player_sign 込みで成立）
TSUMEGO_SUCCESS_LEAD = 0.0


# スコアだけでは「成功している」と判定できないので、ownership でも裏を取る（1子平均）。
# 枠の代償地帯が未決着だとスコアが詰碁の成否から切り離される: 実測 case Q（2026-07-31）は
# 相手石が 12子すべて生存（−0.99/子）なのに手番側 +10.45目で、全盤 20000visits の最善手が
# 枠の充填部（B9 v17448）＝黒はどう打っても勝てる盤になっていた。枠なし盤ではもっと露骨で、
# case H は +27.69目・相手石 −0.15/子。
#
# 既存16ケースの実測（成功＝手番側から見た関係石の 1子平均 ownership）:
#   成功している局面  D/E/J/K/L/M/O/P … +0.94〜+1.00
#   失敗している局面  F/G/G2/H/F2/I/N/Q … −0.15〜−1.00
# 境界は −0.15 と +0.94 の間に 1.09 の空白があり、どこを取っても分離できる。0.5 は
# `tsumego_frame.FRAME_SOLVER_ALIVE_OWNERSHIP` と同じ「その石群は生きているか」の閾値。
TSUMEGO_SUCCESS_OWNERSHIP = 0.5

# コウ脱出（`_ko_escape_choice`）が**コウの選択手を捨てて** clean 対抗馬を採用するのに要求する
# 成立の確認レベル。採用バーが `ko_success_ownership`(0.5) ちょうどだと、閾値すれすれの
# ノイズ成立が「答えが本当にコウの詰碁では clean 候補が成立判定を通らないので脱出は何もしない」
# という安全弁を素通りする（実測 2026-08-15 回答帳 92ef635c45 d2: アプリの正解 A6＝コウ経路
# 〈手順末尾がコウの取り合い〉を、E1 検証値 **+0.51/子** が 0.5 を紙一重で通って差し替え誤答）。
# 校正済みの正しい脱出採用は O A11 +0.99 / T L1 +1.00＝全部 0.9 の上、正しく落とす側は
# F −0.97〜−0.99＝はるか下で、0.5〜0.9 の帯に校正ケースは1つも無い。外し方は「採用しない＝
# コウを維持」で従来の安全側
TSUMEGO_KO_ESCAPE_ADOPT_CONFIRM = 0.9

# クラス格上げ（`_ko_promotion_choice`）の root movesOwnership 事前ふるいで「解析0本のまま
# 省略してよい」と信じる下限。事前ふるいは軽量な副産物シグナルで、校正済みの正解 clean 手は
# +0.98〜+1.00 に張り付く一方、**+0.37〜+0.5 の閾値近傍で run ごとに flip する**
# （実測 2026-08-15 回答帳 4d3f678f77: root は +0.37〜+0.47 近傍で揺れて格上げ自体が走らない
# run があるが、子局面 verdict は別プロセス3回とも D5 +0.11〜+0.21＝不成立 / 正解 B5
# +0.95〜+0.98＝成立と毎回正しく指す）。`FRAME_SOLVER_CONFIRM_OWNERSHIP` と同じ発想＝
# 閾値近傍の「成立」は信頼できる測定（子局面 verdict・wRN=0・ud12）で確かめてから省略する。
# この帯（0.5〜0.9）に入るのは閾値近傍の手番だけなので、通常手番のコスト0本は不変。
TSUMEGO_PROMOTION_ROOT_CONFIRM = 0.9


def tsumego_region_stones_by_player(stones, region_of_interest, player):
    """リージョン内の石を (手番側, 相手側) の座標リストに分ける。リージョンが無ければ全石。"""
    split = lambda mine: tsumego_gain_stones(  # noqa: E731
        [s.coords for s in stones if (s.player == player) == mine], region_of_interest
    )
    return split(True), split(False)


# 枠の壁の色＝攻め方の色。`tsumego_frame.put_border` は frame_range の4辺に**攻め方の色**の石を
# 敷き、`mark_region_corners` が**同じ frame_range** をリージョンにするので、リージョン境界線
# （盤端でない辺）に並ぶ石列がそのまま「どちらが攻め方か」を表している。
#
# 実測 2026-07-31（保存済み19ケースの SGF を境界線で数えた）: 枠ありは全ケースで境界線が
# **単色100%・占有率100%**（case T: x=2 が W7/7 と y=6 が W11/11、case M: W9/9・W9/9、
# case O: B10/10・B9/9）、枠なしは境界線に石が1つも無いか1子だけ（case R: 13点中 B1＝占有率0.08）。
# 0.08 と 1.00 の間は桁で空いているので、占有率と純度の二重ゲートで安全に分離できる。
#
# 枠が壊れている（攻め方推定が反転した）キャプチャでは壁も反転色で敷かれるが、そのとき
# 判定が壁に追随するのは**正しい**: 枠が反転していればスコアも ownership もその枠の役割に
# 従って出るので、盤に書かれている役割こそがその局面の意味論になる（実測 case F/G/S の
# 保存 SGF は反転枠のまま保存されており、この判定も反転側を返す）。役割そのものの是正は
# `tsumego_frame.extremum_stones` 側の仕事。
TSUMEGO_WALL_MIN_OCCUPANCY = 0.7
TSUMEGO_WALL_MIN_PURITY = 0.9


def tsumego_wall_lines(region_of_interest, board_size):
    """枠の壁が乗りうる線＝リージョン境界のうち盤端でない辺の座標列。

    盤端に接している辺には壁が要らない（盤の縁がそのまま壁になる）ので候補から外す。
    """
    if not region_of_interest:
        return []
    xmin, xmax, ymin, ymax = region_of_interest
    size_x, size_y = board_size
    lines = []
    if xmin > 0:
        lines.append([(xmin, y) for y in range(ymin, ymax + 1)])
    if xmax < size_x - 1:
        lines.append([(xmax, y) for y in range(ymin, ymax + 1)])
    if ymin > 0:
        lines.append([(x, ymin) for x in range(xmin, xmax + 1)])
    if ymax < size_y - 1:
        lines.append([(x, ymax) for x in range(xmin, xmax + 1)])
    return lines


def tsumego_solver_attacks(stones, region_of_interest, board_size, player):
    """手番側（解く側）が攻め方かを枠の壁の色から判定する。判定できなければ None。

    **詰碁の正解順序は役割で逆転する**:

        攻め方（殺す）  無条件死 > コウ > セキ（相手が生きた＝失敗）
        守り方（生きる） 無条件生き > **セキ > コウ**（コウダテ次第＝条件付き）

    セキが守り方にとって「コウより上」なのは、盤全体のコウダテという外部条件に頼らず
    無条件に石が助かるから。ところが選択則が使うスカラー（pointsLost・gain・同深さ検証値）は
    どれも「どれだけ得したか」を測るので、守り方のセキ（地は0目・相手も生きる）は
    コウ勝ち（相手を取り切る）より必ず下に出る。**目数ではクラスの順序を表現できない**。

    実測 2026-07-31 case T（13路下辺・黒が守り。正解 L1＝セキ、AI は J2＝コウ生き）:

        root 目数    J2 -0.34 / L1 +4.30   ← 目数ガード(best+2.0)が正解を落とす
        gain         J2 +0.20 / L1 -3.83
        同深さ検証値 J2 -16.66 / L1 -19.79（全リージョン石＝相手33子に支配される）
        **自石だけ**  J2 +0.99/子 / L1 +1.00/子  ← 順序が正しく出る唯一の尺度

    つまり役割が分かって初めて「何を見れば成否か」が決まる（攻め方＝相手石が死んだか、
    守り方＝自石が生きたか）。両方測って厳しいほうを採る従来のヘッジは、守り方では
    「相手が生きている＝失敗」と読んでしまい、セキを必ず失敗側に落とす。

    判定できない（枠なし・壁が読めない）場合は None を返し、呼び出し側は従来の
    役割非依存の挙動を維持する。枠なしケース（G2/F2/H/I/N/R）は全てこの経路。
    """
    lines = tsumego_wall_lines(region_of_interest, board_size)
    if not lines:
        return None
    at = {s.coords: s.player for s in stones}
    colors = set()
    for line in lines:
        placed = [at[c] for c in line if c in at]
        if not line or len(placed) < TSUMEGO_WALL_MIN_OCCUPANCY * len(line):
            continue  # 石がまばらな辺は壁ではない（枠なし盤の境界線）
        top = max(set(placed), key=placed.count)
        if placed.count(top) >= TSUMEGO_WALL_MIN_PURITY * len(placed):
            colors.add(top)
    if len(colors) != 1:
        return None  # 壁が無い、または辺ごとに色が食い違う＝枠として読めない
    return colors.pop() == player


def tsumego_role_stones(own_stones, opponent_stones, solver_attacks):
    """役割から「詰碁の成否を担っている石」を選ぶ。役割不明なら従来どおり両方。

    殺す詰碁では手番側の石は壁と連絡して自明に生きており、生きる詰碁では相手側の石が
    自明に生きている。**自明に生きている側を混ぜると成否の信号が薄まる/反転する**ので、
    役割が分かるときは担っている側だけを見る（`tsumego_solver_attacks` の実測を参照）。
    """
    if solver_attacks is None:
        return list(own_stones) + list(opponent_stones)
    return list(opponent_stones if solver_attacks else own_stones)


def tsumego_success_ownership(
    root_ownership, own_stones, opponent_stones, board_size, player_sign, solver_attacks=None
):
    """手番側が詰碁として成功しているかの ownership 尺度（1子平均）。

    成功の中身は問題の種類で違う（殺す詰碁＝相手石が死ぬ／生きる詰碁＝自石が生きる）が、
    どちらも「手番側がその石を所有している」＝`player_sign * ownership` が正、で表せるので
    符号は共通に取れる。役割が分かるなら**成否を担っている側の石だけ**を見る
    （`tsumego_role_stones`）。

    `solver_attacks=None`（枠なし等で役割が読めない）ときだけ従来どおり両方を測って
    **小さいほう**を採る。min は生きる詰碁で相手（攻め方）の石が生きたまま＝負に出るので、
    成功していても「成功していない」側に倒れる（実測 case M: 自石 +1.00 / 相手石 −0.93）。
    誤ってスキップしないほうが安全側なので役割不明時のヘッジとしては妥当だが、**役割が
    分かるなら使ってはいけない**: 守り方の正解がセキのとき（相手も生きるのが正常）
    「失敗」と読まれ、コウ機構が走ってセキより下のコウを持ち上げてしまう
    （詰碁の順序は守り方では 無条件生き > セキ > コウ。実測 case T）。

    ownership が取れない（`_enable_ownership=false` 等）／石が1つも無ければ None を返す
    ＝判定材料なしとして ownership 側の条件を課さない（従来どおり目数だけで振り分ける）。
    この経路は `select_tsumego_move` が None を返して最善手フォールバックする局面と同じで、
    ここで例外を投げるとフォールバックごと壊れる。
    """
    if not root_ownership:
        return None
    groups = (
        [tsumego_role_stones(own_stones, opponent_stones, solver_attacks)]
        if solver_attacks is not None
        else [own_stones, opponent_stones]
    )
    per_stone = [
        tsumego_absolute_ownership(root_ownership, stones, board_size, player_sign) / len(stones)
        for stones in groups
        if stones
    ]
    return min(per_stone) if per_stone else None


def tsumego_already_succeeded(
    best_normal,
    threshold=TSUMEGO_SUCCESS_LEAD,
    success_ownership=None,
    ownership_threshold=TSUMEGO_SUCCESS_OWNERSHIP,
):
    """通常評価の最善手だけで既に成功しているか（＝コウに持ち込む理由が無い）。

    詰碁の正解は目数ではなく**結果の順序**で決まる: 無条件に殺す（生きる） > コウ > セキ。
    目数はクラス内のタイブレークにすぎず、クラスを跨いだ比較には使えない。ところが
    コウ勝ち前提のノードは攻め方が1手多く打ち相手石を1子取った局面なので、
    **無条件の成功より高い目数が出てしまう**（実測 case E: 無条件死 +11.44目 < コウ勝ち +12.50目）。

    そこで目数で殴り合わせる前に、通常最善が既に成功しているかで振り分ける。コウ勝ち前提の
    役目はもともと「枠の中では攻め方のコウダテが乏しく、正解のコウ手がセキより悪く見える」
    局面の**救済**に限られる（追記4）。既に成功しているならその救済は不要で、
    コウに持ち込むのは慣習上むしろ格下げになる。

    ただし**目数だけでは成否を判定できない**（`TSUMEGO_SUCCESS_OWNERSHIP` 参照。枠の代償地帯が
    未決着だとスコアが詰碁から切り離され、実測 H/Q の2ケースで「成功していないのに成功」と
    出る）。`success_ownership` が渡されたら ownership でも裏を取り、**両方が成功と言うときだけ**
    スキップする。判定を厳しくする方向にしか動かないので、外れても保険（`ko_win_margin`）の
    効いた従来経路に落ちるだけ。
    """
    if best_normal <= threshold:
        return False
    return success_ownership is None or success_ownership >= ownership_threshold


def tsumego_ko_beats_normal(ko_value, best_normal, margin):
    """コウ勝ち前提の評価が「結果を変える」幅で通常最善を上回っているか。

    コウ勝ち前提のノードは（手を打つ → 守り側が取る → 取り返す）と進めた局面なので、
    攻め方が1手多く打ち相手の石を1子取った状態になっている。つまり通常最善との比較は
    構造的に数目ぶんコウ側へ偏っており、素の大小比較だと「通常最善が既に無条件で殺して
    いるのに、おまけの分だけコウが勝つ」ことが起きる。実測 2026-07-30（case E）:

        K1  1776visits  無条件に殺して      +11.44目  ← 正解
        L1     1visit   実際は -34.26目 / コウ勝ち前提 +12.50目（差 +1.06目）← 選ばれた

    一方コウが本当の正解である問題では通常最善はセキ止まり等の失敗なので、差は桁違いに
    大きい（実測: セキ -12.3目 に対しコウ勝ち前提 +8.1目 = 差 +20.4目）。枠は「攻め方成功
    = offence_to_win(5)目勝ち」に調整する設計で成功と失敗は約10目離れるため、その半分を
    要求することで「コウが結果を変えるのか、おまけ分の上積みなのか」を切り分けられる。
    """
    return ko_value > best_normal + margin


def _chain_and_liberties(game, coords):
    """指定座標の連と呼吸点座標を返す。石が無ければ (None, [])"""
    x, y = coords
    chain_id = game.board[y][x]
    if chain_id < 0:
        return None, []
    size_x, size_y = game.board_size
    liberties = set()
    for stone in game.chains[chain_id]:
        sx, sy = stone.coords
        for nx, ny in ((sx + 1, sy), (sx - 1, sy), (sx, sy + 1), (sx, sy - 1)):
            if 0 <= nx < size_x and 0 <= ny < size_y and game.board[ny][nx] < 0:
                liberties.add((nx, ny))
    return game.chains[chain_id], sorted(liberties)


def tsumego_simulation_game(game, node):
    """本譜のツリーを汚さずに読みを進めるための使い捨てゲームを作る。作れなければ None"""
    try:
        sim = BaseGame(katrain=game.katrain, move_tree=GameNode(properties=copy.deepcopy(game.root.properties)))
        for path_node in node.nodes_from_root[1:]:
            if path_node.move is None:
                return None  # 途中に着手以外のノード（追加配置等）がある局面は諦める
            sim.play(path_node.move, ignore_ko=True)
    except Exception:
        return None
    return sim


def tsumego_ko_win_node(game, node, move):
    """コウになる候補手について「攻め方がコウに勝った局面」のノードを返す。コウでなければ None。

    詰碁ではコウダテがあるものとして正解が決まる（コウに持ち込めればそれが最大の成果）。
    一方この枠の中では攻め方のコウダテが乏しく、KataGo は「コウは守り側が勝つ＝無価値」と
    正しく読んでしまうため、殺せないセキ等の劣る手を選ぶ（実測 2026-07-30: 正解のコウ手が
    -21.7目、セキの手が -12.3目。コウを黒が勝った局面は +8.1目）。
    そこでコウの手だけは取り返した後の局面で評価し、詰碁の慣習に合わせる。

    判定は「自分の1子が呼吸点1 → 守り側がそこを取る → 取り返しがコウで禁じられる」という
    形かどうかで、KaTrain 自身の着手判定に委ねる。取られる1子は打った石自身とは限らない
    （殺す詰碁では打った石自身、生きる詰碁では別の自石が取られてコウになる形が普通に出る）。
    """
    sim = tsumego_simulation_game(game, node)
    if sim is None:
        return None
    player = move.player
    opponent = "W" if player == "B" else "B"
    try:
        after_move = sim.play(move)
    except IllegalMoveException:
        return None
    # 打った石自身を最優先で試し、次に他の1子アタリを試す
    others = sorted(
        {
            chain[0].coords
            for chain in sim.chains
            if len(chain) == 1 and chain[0].player == player and chain[0].coords != move.coords
        }
    )
    for coords in [move.coords] + others[:_TSUMEGO_KO_MAX_ATARI_STONES]:
        sim.set_current_node(after_move)
        chain, liberties = _chain_and_liberties(sim, coords)
        if chain is None or len(chain) != 1 or len(liberties) != 1:
            continue
        try:
            sim.play(Move(coords=liberties[0], player=opponent))
        except IllegalMoveException:
            continue
        try:
            sim.play(Move(coords=coords, player=player))
        except IllegalMoveException as e:
            if "Ko" not in str(e):
                continue
        else:
            continue  # 取り返せてしまう＝コウではない
        return sim.play(Move(coords=coords, player=player), ignore_ko=True)
    return None


# 同着バンドのコウ検査: 守り方の最善応手 PV を並べ直す深さと、検査する候補数の上限。
# 実測 case K はコウ形が応手 PV の ply2（B11）に出る。深くするほど詰碁と無関係な
# 偶発コウを拾うリスクが増えるので、リージョン制限とセットで短めに切る
TSUMEGO_TIE_KO_PLIES = 6
TSUMEGO_TIE_KO_MAX_CANDIDATES = 4

# コウ経路検査で歩く応手の「拮抗」閾値と本数上限。守り方の最善応手が1本に読み切られていれば
# その PV だけで足りるが、コウを仕掛ける抵抗と穏健な応手が拮抗する局面では 800visits の解析
# ごとに top が入れ替わる（実測 case M 2026-07-30: B M2 への白応手 K1 v144 vs M4 v103 =
# 比 0.72。top 1本だけを歩く旧実装は M4 が top に振れた run でコウを見逃し 3run 中 2 で
# 素通りした）。守り方が選べる競争力のある抵抗のどれかにコウがあるなら、その候補はコウ経路。
# 比 0.5 未満の応手は doomed な抵抗として無視する（実測 case M の K1 子局面: 白 M2 の
# 取り返しは v27/M4 v230 = 比 0.12 で沈む＝正解 K1 は安定して clean）
TSUMEGO_KO_REPLY_RATIO = 0.5
TSUMEGO_KO_REPLY_MAX = 3

# コウ経路検査の子局面解析だけ wideRootNoise を切る。**応手の visits 比を揺らしていた正体はこれ**。
# wRN は root の policy に Dirichlet ノイズを足して候補リストを広げる設定で、run ごとにノイズを
# 引き直すため「守り方の応手にどう visits が配られるか」が毎回変わる。visits を増やしても消えない
# 種類の揺れ（1回の探索の間ずっと同じノイズが乗る）。既存の「死活の裁定クエリに wRN を効かせない」
# （`FRAME_VALIDITY_WIDE_ROOT_NOISE`）と同じ話で、着手選択の設定を裁定に流用してはいけない。
#
# 実測 case M（2026-07-31、M2 の子局面 800visits・プロセスを分けて4 trial）:
#
#   wRN=0.04  M4 v90〜117 / K1 v58〜75  = 比 0.44〜0.88（**本番フローでは 3/6 で 0.5 を割った**）
#   wRN=0     M4 v663〜666 / K1 v98〜101 = 比 **0.15 が 4/4 で不動**、残りの応手は全部 v1
#
# つまり現行の 0.5 ゲートは「ノイズが本物のコウ応手の取り分を水増ししてくれた時だけ当たる」
# 偶然の産物で、visits を増やすほど真値 0.15 に収束して**外れやすくなる**。
TSUMEGO_KO_SCREEN_WIDE_ROOT_NOISE = 0.0

# 選択手を検査するときだけ使う敏感側の比。**検出漏れと誤検出のコストが非対称**なので閾値を分ける:
#
# - 選択手のコウを**見逃す**と、クラス裁定（無条件 > コウ）がそもそも走らず、コウ手がそのまま
#   打たれる（case M の誤答そのもの）。この機構が黙って no-op になる唯一の経路。
# - 対抗馬を**過検出**すると clean な格下げ先が消え、`tsumego_class_screen_all_ko` が真になって
#   前提が偽のままコウ脱出が走る（case R）。対抗馬側は保守的な `TSUMEGO_KO_REPLY_RATIO` のまま。
#
# 値は wRN=0 の実測（同 800visits、コウに到達する応手の最小比）から:
#
#   検出すべき  M A12 0.09/0.13 ・ M M2 0.15(×4) ・ O B12 0.42/0.78 ・ P H1 1.00 ・ R G13 1.00
#   clean のまま K C13 **0.02**(×2) ・ M K1 なし ・ P J1 なし ・ O A11 なし
#
# 0.05 は K C13 の 0.02 と case K A12 の 0.09 の間（両側 2.5倍/1.8倍）。**単一の閾値では分離
# できない**ことも実測済みで、格下げ先まで同じ敏感さで検査すると case R の J13(0.10〜0.16)・
# D8(0.04〜0.05) が全部コウになり、全員コウ→脱出の誤爆に化ける。
TSUMEGO_KO_REPLY_RATIO_CHOSEN = 0.05

# コウ経路検査の子局面解析で、リージョン外の着手を禁じる深さ（avoidMoves の untilDepth）。
# 既定のリージョン解析は untilDepth=1 で root の着手選択だけを枠内に縛るが、**PV は ply2 以降
# 枠へ自由に出ていける**。詰碁を読み切った KataGo にとって負けている側の局所の抵抗は枠の一点と
# 同値なので、守り方の PV は肝心のコウを打たずに枠へ手抜きする＝検査の証拠そのものが消える。
#
# 実測 case P（2026-07-31、13路下辺・黒番3手目。正解 J1 に対し AI は同着バンドの visits
# タイブレークで H1 を選び、白 J1・黒 L2 の後に白 G1 が黒 H1 を1子取ってコウ）: H1 の子局面で
# 白の最善応手 J1（v59〜91 で単独首位＝応手の選択自体は安定）の PV が
#
#   untilDepth=1   `J1,L2,J12,...`  ply3 で枠外(J12)へ手抜き → コウ検出 **1/4**
#   untilDepth=6   `J1,L2,G1,...`   局所に留まりコウに到達   → コウ検出 **4/4**
#
# （プロセスを分けた 4 trial。GUI 実戦は 1/4 の側を外して誤答した）。無条件の正解 J1 は
# どちらの深さでも 4/4 clean なので、深く縛っても偽陽性は増えていない。
# 歩く深さと同じだけ縛るのが自明な整合点（PV を見る範囲＝局所を強制した範囲）。
TSUMEGO_KO_REGION_UNTIL_DEPTH = TSUMEGO_TIE_KO_PLIES

# 同深さ ownership 判定（`_region_child_verdict` / `_child_verdicts`）でリージョン外を禁じる深さ。
# **コウ検出の PV 歩き（`TSUMEGO_TIE_KO_PLIES`）と同じ数字を使ってはいけない** — 上の 6 は
# 「PV を何手ぶん証拠に使うか」で決めた数字で、「その死活が何手で決着するか」とは無関係。
# 判定が「その手で相手が死ぬか」を聞くものである以上、拘束は**局所の攻防が終わるまで**要る。
# 拘束が切れた ply で守り方は枠外へ逃げられ、逃げた＝その群を捨てた局面が評価されるので、
# **失敗手が「相手は死んだ」と読まれる**（詰碁の成否と逆の答えが返る）。
#
# 実測 case Y（2026-08-02、13路左下・枠あり・黒は攻め方。正解 B1＝白 C1・黒 A2 のコウ。
# 実戦は A4 で白の無条件生き＝詰碁アプリも A4 の時点で不正解判定）。A4 の子局面の白6子:
#
#   untilDepth=6    +0.71 / +0.78（800visits）・+0.96（6000visits）  ＝「白は死んだ」で**誤り**
#   untilDepth=10   -0.93 / -0.95     untilDepth=12  -0.95 / -0.97    ＝「白は生きた」で正しい
#
# ud6 の PV は `W A2,B A3,W C3,B A5,W D1,B C1` と進んだあと **ply7 で白が M5（枠外）へ手抜き**し、
# 次の黒 C2 で全部取られている。この詰碁は白が ply7 の A1（コウ取り）で2眼を作って生きる形なので、
# 拘束が ply6 で切れると白の正着がちょうど地平線の外に落ちる。**深さでも visits でも直らない**
# （6000visits にすると +0.96 とむしろ確信が強まる＝探索を増やすほど「逃げる」読みに収束する）。
#
# 12 を採るのは ud10/12/16 が case Y で同じ答え（-0.93〜-0.97）に収束し、かつ校正済みの判定を
# 1つも動かさないから（800visits・各 ud で実測。発火すべき側と発火してはいけない側の両方を測った）:
#
#   発火すべき   K C13 +0.99 / L J6 +0.99〜+0.98 / M K1 +0.99 / P J1 +0.99（格下げ先）
#                O A11 +0.99 / T L1 +1.00〜+0.97（脱出の採用手）
#   発火不可     V K10 -1.00→-0.93 / W J1 -0.24→-0.60（ヘッジ、深いほど安全側）/ Y A4 +0.78→**-0.97**
#
# ＝ ud6 で唯一閾値 0.5 の反対側に居たのが case Y。コウ検出（`_ko_route_screen`）の拘束は 6 の
# ままにする（あちらは PV を 6 手しか歩かないので、深くすると偶発コウを拾う側のリスクだけ増える）。
TSUMEGO_VERDICT_UNTIL_DEPTH = 12

# ソルバの答えを KataGo と突き合わせるときに、**第2段**で測る「本命」の本数
# （`_solver_answer_rejected`）。第1段（ソルバ手自身の成立確認・解析1本）は**毎手走る**ので、
# この定数が効くのは第1段が「成立していない」と出た手番だけ。実測 2026-08-09 の真の誤答13件は
# 記録手の visits 順位が 0位×9 / 1位×4 で、2 にすると 1位止まりの4件も射程に入る
# （第2段は並列1バッチなので待ちは1本ぶん）。
TSUMEGO_SOLVER_CROSS_CHECK_CANDIDATES = 2

# 「候補が拮抗しているか」の判定（`tsumego_decision_is_ambiguous`）。visits 上位5手を見て、
# 2位/1位の visits 比と、目数の最良・次点の差の**両方**で1手に集中していれば dominant。
#
# 実測 2026-08-10（回答帳420手順・1373判断・spec `2026-08-10-tsumego-ambiguity-analysis.md`）:
# 誤答は拮抗した手番に集中している。**白の応手後（depth>=2）では dominant 619/624=99.2% に対し
# ambiguous 252/329=76.6% で、失敗82件のうち77件（94%）が ambiguous 側**。初手も含めた全体で
# dominant 95.8%(848) / ambiguous 72.4%(525)、chi2(Yates)=152.75。
# 反実仮想「常に KataGo の visits 1位を打つ」との対比較でも、選択則は ambiguous で有意に有益
# （+44判断・McNemar p=1.4e-4）、dominant で有意に有害（-15判断・p=0.0041）だった。
#
# 閾値はこの計測に使った値そのもの。**判定は root リージョン解析の結果だけで決まる純関数**で、
# 追加クエリを一切必要としない。
TSUMEGO_AMBIGUOUS_VISIT_RATIO = 0.15
TSUMEGO_AMBIGUOUS_POINTS_GAP = 1.0
TSUMEGO_AMBIGUOUS_TOP_N = 5

# **やってはいけない: 拮抗した手番だけ読みを深くする（実測で却下・2026-08-10）**
# 「拮抗手番で落ちた145手順を 1800→5000visits で回すと22件（15.2%）が正解に変わる」のは事実だが、
# それは**既に失敗していた手順だけを測った＝結果で選別した標本**で、手を入れ替える変更なら何であれ
# 一定割合が「回復」する。同じ 5000visits を**以前正解していた**手順60本に掛けると **9本（15.0%）が
# 壊れた**（run 間ノイズは 3.3%）。420手順に外挿すると 回復 +27.5 / 破損 −35.9 ＝ **差引 −8.3手順**で、
# しかも所要時間は倍（中央 4.2→8.3秒・20秒超 1→8件）。深い読みは改善ではなく**シャッフル**。
# 実装も試した（root 解析を撃ち直してノードにマージ）が、マージは1800v と 5000v の候補が
# 混ざるぶんさらに悪く、69手順の A/B で 獲得4 / 損失7 だった（うち6件は深掘りした判断そのもので失敗）。
# **「効いた」を主張する前に、以前正解していた側の破損率を必ず測ること。**

# コウ「権利」の検出（`tsumego_defender_ko_points`）を歩く深さ。PV が実際にコウを打つことを
# 要求する既存判定（`tsumego_pv_reaches_region_ko` の1子取り検査）より**短く**切る。
#
# なぜ第2の判定が要るか: リージョン解析は `untilDepth` で両者を枠内に縛るので、**守り方は
# コウダテを打てない**。するとコウを仕掛けることは守り方にとって純粋な損になり、KataGo は
# それを正しく「打つ価値なし」と読む。ところが詰碁の裁定は逆で、攻め方にとって
# 「コウで殺す」は「無条件に殺す」より下のクラスに落ちる。**コウが問題になる局面ほど
# エンジンはそのコウを打たない**ので、PV を証拠にする判定は肝心なときに黙る。
#
# 実測 case U（2026-07-31、13路左下・黒番初手。正解 C1 に対し AI は A3 を打ち、白 C1 →
# 黒 D1 がアタリ → 白 E1 の1子取りでコウにされて不正解）: 白のコウ抵抗 C1 は
# **visits比 0.01**（v7/617）で敏感側の 0.05 にも届かず、しかも C1 自身の PV
# `C1,A4,D6,E6,D7` にコウ手 E1 が現れない（KataGo は C1 を黒+8.99＝白の損と評価）。
# 応手を比 0.00 まで全部歩いても PV 由来の検出は 0/5 run だった。一方「白がコウ取りを
# 打てる状態になったか」で見ると **5/5 run で ply5 に立つ**（正解 C1 は 5/5 clean）。
#
# 深さを 5 で切る理由は、この証拠が PV より弱いぶん偶発コウを拾いやすいから。実測の
# 内訳（両側・19ケース）:
#
#   検出すべき   U ply5 ・ L ply3 ・ P ply3 ・ F ply3/5 ・ R(D8) ply5
#   clean のまま **G2 の正解 C13 ply7** ・ **R の C8 ply7** ・ K(A10) ply7
#
# ply7 の3件はいずれも詰碁と無関係な偶発コウで、真陽性は ply5 までに収まる。
TSUMEGO_KO_AVAIL_PLIES = 5

# PV 判定（判定1）で、**候補手を打つ側が候補手より前から打てたコウ取り**を PV の途中（ply>=1）で打っても
# コウ経路と数えない。守り方側の判定2 と同じ「候補手より前から打てたコウは局面の性質」の適用で、
# 判定1 は従来これを免除していた。実測 2026-09-04 case AA@6（transformer b10c384）: 正解 N5 の応手 K1 の PV が
# K4（着手前からアタリの白 K5 を取る後始末＝盤面の性質）でコウ形を作り N5 がコウ経路に化け、コウ脱出が
# N1（全盤 3000visits では白 +0.29/子＝生き・16 目損）を採用して誤答した。守り方側の既存コウを PV が打つ形
# （case T の J2 → 白 L1 でコウ生き）は候補の結果を左右するので除外しない＝除外は打つ側の既存コウだけ。
# 候補手自身（ply0）がその既存コウを取る形（case L の L5）は従来どおりコウ経路。
# **適用は選択手（incumbent）の検査だけ**（`_ko_route_screen(..., ignore_mover_preexisting=True)`）。脱出候補・格下げ先の
# 検査（`_region_child_verdict` / pool[1:]）にも掛けると、コウ経路だった対抗馬が「無条件」に化けてコウに勝った前提の
# ownership で採用される（実測 2026-09-04 回答帳 538 手順の A/B: 改修起因の破損 6 件〈脱出採用 3・格下げ 3〉が全部この型）。
TSUMEGO_KO_PV_IGNORE_MOVER_PREEXISTING = True


def tsumego_defender_ko_points(sim, defender, region_of_interest):
    """守り方が**今すぐ**打てるコウ取りの点（リージョン内）を集合で返す。

    コウ取り＝その一手で相手の1子を取り、取った石自身が呼吸点1になり、相手の取り返しが
    KaTrain の着手判定でコウとして禁じられる形（`tsumego_pv_reaches_region_ko` の判定と同じ）。
    違いは「PV がその手を打つか」を問わないこと — 打たれなくても**打てる**なら、守り方は
    いつでもコウにできるのでその局面はコウのクラスにいる。

    試し打ちする点は先に chains から絞る: KaTrain の Ko 例外は「直前の手がちょうど1子取り」の
    ときしか発火しない（`_validate_move_and_update_chains` の ko_or_snapback）ので、コウ取り点は
    必ず**攻め方の1子連で呼吸点がちょうど1つ**の、その唯一の呼吸点。これは必要条件のフィルタで、
    成立の判定そのものは従来どおり実打ち（KaTrain の着手判定）に委ねる＝返る集合は総当たりと
    同一（等価性は test_tsumego_ko の総当たり参照実装との比較で担保）。
    リージョン内の全空点を試し打ちする総当たりは、`play`/`set_current_node` が盤面全体を
    ゼロから再計算するため1回あたり約0.13秒かかり、コウ詰碁の着手決定の約8割を占めていた
    （実測 2026-08-02: 13路・空点約100点 × 最大3回の全盤再計算 × 87呼び出し ＝ 11.7秒）。

    sim は使い捨ての局面を渡すこと（試し打ちのぶんノードが増える。盤面は毎回戻す）。
    """
    attacker = "W" if defender == "B" else "B"
    size_x, size_y = sim.board_size
    xmin, xmax, ymin, ymax = (0, size_x - 1, 0, size_y - 1) if region_of_interest is None else region_of_interest
    xlo, xhi = max(0, xmin), min(xmax, size_x - 1)
    ylo, yhi = max(0, ymin), min(ymax, size_y - 1)
    candidates = set()
    for chain in sim.chains:
        if len(chain) != 1 or chain[0].player != attacker:
            continue
        _, liberties = _chain_and_liberties(sim, chain[0].coords)
        if len(liberties) != 1:
            continue
        x, y = liberties[0]  # 呼吸点は空点なので「空点だけ試す」条件も自動的に満たす
        if xlo <= x <= xhi and ylo <= y <= yhi:
            candidates.add((x, y))
    base = sim.current_node
    points = set()
    for x, y in sorted(candidates):
        try:
            sim.play(Move(coords=(x, y), player=defender))
        except IllegalMoveException:
            sim.set_current_node(base)
            continue
        chain, liberties = _chain_and_liberties(sim, (x, y))
        if chain is not None and len(chain) == 1 and len(liberties) == 1:
            try:
                sim.play(Move(coords=liberties[0], player=attacker))
            except IllegalMoveException as e:
                if "Ko" in str(e):
                    points.add((x, y))
                # 自殺手等でそもそも取り返せない形はコウではない
        sim.set_current_node(base)
    return points


def tsumego_competitive_replies(replies, ratio=TSUMEGO_KO_REPLY_RATIO, max_replies=TSUMEGO_KO_REPLY_MAX):
    """visits 降順で top と拮抗する応手（比 ratio 以上）を最大 max_replies 本返す"""
    ordered = sorted(replies, key=lambda m: -m.get("visits", 0))
    if not ordered:
        return []
    top_visits = ordered[0].get("visits", 0)
    return [r for r in ordered[:max_replies] if r.get("visits", 0) >= ratio * top_visits]


def tsumego_pv_reaches_region_ko(
    sim, first_player, pv, region_of_interest, max_plies=TSUMEGO_TIE_KO_PLIES, ignore_mover_preexisting=False
):
    """PV を sim の現局面から並べ直し、リージョン内でコウのクラスに入るかを返す。

    判定は2本立て（どちらか成立でコウ経路）:

    1. **PV がコウ形の1子取りに到達する** — 取った石が単独・呼吸点1で、相手の取り返しが
       KaTrain の着手判定でコウとして禁じられる形。
    2. **守り方がコウ取りを打てる状態になる**（`tsumego_defender_ko_points`、深さ
       `TSUMEGO_KO_AVAIL_PLIES` まで）— PV がそのコウを打たなくても数える。リージョン解析は
       守り方からコウダテを取り上げるので、**コウが争点の局面ほど KataGo はそのコウを
       打たない**（実測 case U: 白のコウ抵抗は visits比 0.01・白の損と評価され、比 0.00 まで
       全応手を歩いても PV 由来では 0/5 run 検出できない）。
       ただし**候補手より前から打てたコウは数えない** — 局面の性質であって候補の性質では
       ないので、数えると全候補が一律コウ経路になりクラス裁定が候補を区別できなくなる
       （実測 case T の L1 / case F2 の N9 / case Q の M13。それらは判定1が別途拾っている）。

    コウ形 = 取った石が単独・呼吸点1で、相手の取り返しが KaTrain の着手判定でコウとして
    禁じられる形。詰碁の正解順序（無条件 > コウ）を同着バンドで効かせるための構造判定で、
    コウでも勝てると KataGo が読み切った局面ではスコア・gain・ownership のどれにも
    クラス差が出ない（実測 case K 2026-07-30: コウで殺す A12 と無条件の C13 が同着）。
    親局面の PV は使えないことに注意 — KataGo は読み切った詰碁への応対を放棄して
    枠へ手抜きするため、肝心のコウが現れない（実測: A12 の親 PV は白 K12 手抜き）。
    リージョン限定の子局面解析（depth1 で守り方が局所応答を強制される）の応手 PV を渡すこと。

    リージョン外のコウ形は枠格子の偶発物なので数えない（実測 probe: 枠内 L5 の偶発コウが
    詰碁と無関係に検出された）。region_of_interest が無い枠なしモードでは盤全体を対象にする。
    sim は使い捨ての局面を渡すこと（この関数は sim に読み筋を書き足す）。PV が現盤面と
    食い違って打てない場合は判定不能としてコウ扱いしない。
    """
    if not pv:
        return False

    def in_region(coords):
        return region_of_interest is None or (
            region_of_interest[0] <= coords[0] <= region_of_interest[1]
            and region_of_interest[2] <= coords[1] <= region_of_interest[3]
        )

    defender = "W" if first_player == "B" else "B"
    # 候補手より前から守り方が打てたコウ取り。これは局面の性質なので候補の判定から除く
    already_available = tsumego_defender_ko_points(sim, defender, region_of_interest)
    # 打つ側が候補手より前から打てたコウ取り（`TSUMEGO_KO_PV_IGNORE_MOVER_PREEXISTING`・選択手の検査だけ opt-in）
    mover_already_available = (
        tsumego_defender_ko_points(sim, first_player, region_of_interest)
        if TSUMEGO_KO_PV_IGNORE_MOVER_PREEXISTING and ignore_mover_preexisting
        else set()
    )
    # 打つ側が既存コウを取ったあと、守り方がそのコウを取り返せる点。同じ既存コウの裏面なので判定2 でも数えない
    ignored_retakes = set()
    for i, gtp in enumerate(pv[:max_plies]):
        if gtp == "pass":
            break
        mover = first_player if i % 2 == 0 else defender
        opponent = "W" if mover == "B" else "B"
        move = Move.from_gtp(gtp, player=mover)
        try:
            played = sim.play(move)
        except IllegalMoveException:
            return False
        chain, liberties = _chain_and_liberties(sim, move.coords)
        if chain is not None and len(chain) == 1 and len(liberties) == 1 and in_region(move.coords):
            try:
                sim.play(Move(coords=liberties[0], player=opponent))
            except IllegalMoveException as e:
                if "Ko" in str(e):
                    if not (i >= 1 and mover == first_player and move.coords in mover_already_available):
                        return True
                    # 打つ側の既存コウ取りは局面の性質なので数えず、そのまま PV を続ける。
                    # 守り方が後でこのコウを取り返す点（liberties[0]）も同じコウの裏面なので判定2 から除く
                    ignored_retakes.add(liberties[0])
                # 自殺手等でそもそも取り返せない形。盤面は変わっていないので PV を続ける
            else:
                sim.set_current_node(played)  # 取り返せた＝コウではない。試した手を外して続行
        # 攻め方が打ち終わって守り方の手番になったところで、新しく立ったコウ取りを見る
        if mover == first_player and i + 1 <= TSUMEGO_KO_AVAIL_PLIES:
            if tsumego_defender_ko_points(sim, defender, region_of_interest) - already_available - ignored_retakes:
                return True
    return False


def tsumego_candidate_reaches_region_ko(
    game, node, candidate_gtp, reply_pv, region_of_interest, max_plies=None, ignore_mover_preexisting=False
):
    """候補手＋守り方の応手 PV を親局面から並べ直してコウ形を検査する。

    検査シーケンスは必ず候補手自身から始めること。コウ形は候補手そのものにも現れる
    （実測 case L 2026-07-30: B L5 が白 L6 を1子取りして自身が呼吸点1になる「打った瞬間に
    コウを開始する手」。守り方は次にコウ禁止で取り返せないため応手 PV にはコウ形が出ず、
    応手 PV だけを歩いた旧実装は L5 を無条件と誤判定した）。応手 PV 側のコウ形
    （実測 case K: A11 → B11）も同じ1回の歩きで拾う。
    """
    sim = tsumego_simulation_game(game, node)
    if sim is None:
        return False
    pv = [candidate_gtp] + list(reply_pv or [])
    if max_plies is None:
        max_plies = 1 + TSUMEGO_TIE_KO_PLIES  # 応手 PV の深さは従来どおり、先頭に候補手が乗る分を足す
    return tsumego_pv_reaches_region_ko(
        sim, node.next_player, pv, region_of_interest, max_plies, ignore_mover_preexisting=ignore_mover_preexisting
    )


def tsumego_decision_is_ambiguous(
    candidate_moves,
    visit_ratio=TSUMEGO_AMBIGUOUS_VISIT_RATIO,
    points_gap=TSUMEGO_AMBIGUOUS_POINTS_GAP,
    top_n=TSUMEGO_AMBIGUOUS_TOP_N,
):
    """この手番は「有力候補が複数ある」か（＝誤答が集中する側か）。追加クエリ不要の純関数。

    dominant（＝1手に集中）の条件は **visits と目数の両方**:
      - visits 2位/1位 < `visit_ratio`
      - 目数の最良と次点の差 >= `points_gap`
    片方だけでは足りない。実測では policy の集中が visits の集中と**直交する第2軸**として
    存在しており、片側だけで切ると別の帯を測ることになる。

    見るのは **visits 上位 `top_n` 手だけ**。全候補プールで目数差を取ると 1visit の手が次点に
    入って差が縮み、計測時（`answer-book-replay-results.jsonl` は top5 しか保存していない）と
    別の集合になる。閾値はその計測に校正されているので、集合の定義も揃える。

    目数は `pointsLost`（root 基準）を使うが、**最良と次点の差**は `relativePointsLost`
    （最善手基準）と定数ぶんしか違わないので同値。どちらも `candidate_moves` の時点で
    打つ側視点に符号済み（.claude/rules/ai-core.md「KataGo 解析結果の扱い」）。

    候補が1手以下なら比較の余地が無いので dominant 扱い（False を返す）。
    """
    ranked = sorted((c for c in candidate_moves if c.get("visits")), key=lambda c: -c["visits"])[:top_n]
    if len(ranked) < 2 or not ranked[0].get("visits"):
        return False
    losses = sorted(c["pointsLost"] for c in ranked if c.get("pointsLost") is not None)
    if len(losses) < 2:
        return False
    dominant = (ranked[1]["visits"] / ranked[0]["visits"]) < visit_ratio and (losses[1] - losses[0]) >= points_gap
    return not dominant


def tsumego_eligible_candidates(candidates, max_points_behind, min_visits):
    """目数ガード・min_visits・ownership 有無を通した候補（gain の競争に参加できる手）"""
    searched = [c for c in candidates if c.get("visits", 0) >= min_visits]
    candidates = searched or candidates
    best_loss = min(c["pointsLost"] for c in candidates)
    return [c for c in candidates if c.get("ownership") and c["pointsLost"] <= best_loss + max_points_behind]


def tsumego_score_best(eligible):
    """目数ガードを通った中で最も目数の良い手＝gain の挑戦者が覆す相手。無ければ None"""
    return min(eligible, key=lambda c: c["pointsLost"]) if eligible else None


def tsumego_gain_contenders(eligible, score_best, min_visit_ratio):
    """目数最善手と探索の深さが比較できる候補だけに絞る（`TSUMEGO_GAIN_MIN_VISIT_RATIO` 参照）。

    visits 情報が無い解析結果ではゲートしない（解析がほぼ進んでいない局面で候補ゼロにすると、
    呼び出し側が「ownership が取れない」と誤認して最善手フォールバックに落ちる）。
    """
    ref = (score_best or {}).get("visits", 0)
    if not ref or min_visit_ratio <= 0:
        return list(eligible)
    return [c for c in eligible if c is score_best or c.get("visits", 0) >= min_visit_ratio * ref]


# gain 争いに参加できなかった候補の救済: gain が選択手をこれ以上上回っていたら同深さ検証にかけ、
# 検証も同じマージンで上回ったときだけ採用する（トリガーと採用の両方に使う）。
# 実測 2026-07-30:
# - case G2（枠なし盤 2手目）: 枠なしでは「殺し損ねても外の空き地で取り返せる」ため目数差が
#   圧縮され、正解 C13 の pointsLost が 1.56〜2.26 とガード帯（best+2.0）を挟んで揺れる＝
#   コイン投げで足切り。gain はリージョン内の石だけの集計なので汚染されず C13 +5.79〜+6.60 vs
#   選択手 B13 -3.19〜-4.09 と差約10。同深さ検証は C13 +8.4 で3run安定
# - case H（枠なし盤 5手目）: 正解 N4 はガード内なのに visit比 0.46〜0.49 < 0.5 で深さゲートに
#   足切り。gain +4.4 で断トツ、同深さ検証 N4 +14.1 vs F7 +9.6（差+4.5）で3run安定
# 採用マージンが通常の覆し（gain_verify_margin 0.3）より厳しいのは、救済は深さゲートを迂回する
# ため偽 gain の候補（case F: N6 +11〜14）も検証まで来るから。偽は検証で -0.24 と負けるので
# +1.0 要求なら noise（±0.3）の安全域が広い。本物は +4.5 / +8.4 で余裕
TSUMEGO_GAIN_RESCUE_MARGIN = 1.0

# 救済で同深さ検証にかける候補数の上限（検証は1候補あたり同深さ解析1本のコスト）。
# トップ1だけでは足りない: 実測 case F2（2026-07-30）で v10 のノイズ手 N9(g+6.77) が gain 1位に
# 立ち、N9 の却下で救済が終わって、2位3位の本物 N11(g+5.41)/M12(g+5.30) が検証の機会を失い
# 誤答 J11 を打った。検証自体は毎回正しく序列化する（N9 -26.9 / N11 -17.1 / M12 -17.2 /
# J11 -19.4）ので、複数候補を検証に渡せば最良の本物が残る
TSUMEGO_GAIN_RESCUE_MAX_CANDIDATES = 3

# 救済候補に課す visits の**床**（root で最も探索された手に対する比）。順位づけではなく桁の切り捨て。
#
# 救済は「深さゲートで足切りされた本物」を拾うために visit比条件を課さない設計だが、その根拠は
# 「本物 0.21〜0.49 と偽 0.24〜0.36 は**重なるので順位づけには使えない**」であって、その帯の
# **1桁下**まで拾えという意味ではない。実測の救済候補の比:
#
#   G2 C13(正解) 0.90 ・ H N4(正解) 0.52 ・ F2 N11/M12(正解) 0.33/0.30
#   **R J13(誤答) 0.036〜0.05**  ← v48/最多 v1337
#
# 実測 case R（2026-07-31、答えがコウの詰碁）: J13 の gain は救済トリガーを超えるが、同深さ検証の
# 差が margin=1.0 をまたいで揺れ（-1.05〜+1.31）、採用された run では J13 自身がコウ経路なので
# D8/C8 へ格下げされて誤答した。**この揺れは wideRootNoise 由来ではない**（wRN=0 でも J13 の
# 子局面だけばらつき 0.63 が残る＝追記25）。答えがコウの詰碁では ply1 の ownership が成否を
# 運ばないので、検証の側では止められない。止められるのは入口の桁だけ。
#
# 0.15 は本物の最小 0.30 と case R の最大 0.05 の中間（両側に 2倍の余裕）。case F の
# 「比 0.31 の gain は既に片側ノイズ」という実測とも整合する（0.15 はさらにその半分）。
TSUMEGO_GAIN_RESCUE_MIN_VISIT_RATIO = 0.15


def tsumego_rescue_candidates(
    candidates,
    contenders,
    chosen,
    root_ownership,
    stones,
    board_size,
    player_sign,
    min_visits,
    rescue_margin=TSUMEGO_GAIN_RESCUE_MARGIN,
    max_candidates=TSUMEGO_GAIN_RESCUE_MAX_CANDIDATES,
    min_visit_ratio=TSUMEGO_GAIN_RESCUE_MIN_VISIT_RATIO,
):
    """gain 争いに参加できなかった候補のうち、同深さ検証にかける価値のある手を gain 降順で返す。

    対象は contenders（目数ガード＋深さゲートを通った候補）に居ない手すべて。条件:
    (1) ownership があり min_visits 以上 (2) gain が選択手を rescue_margin 超えて上回る
    (3) visits が root 最多手の `min_visit_ratio` 以上。

    (3) は**順位づけではなく桁の切り捨て**。visit比で「本物か偽か」を決めることはできない
    （実測 case H: 本物 N4 の比 0.46 と case F の偽 N7 の比 0.24〜0.36 は重なる）ので、
    その帯の判定は従来どおり同深さ検証に委ねる。落とすのは**1桁下**だけ
    （`TSUMEGO_GAIN_RESCUE_MIN_VISIT_RATIO` のコメント参照。実測 case R の誤答 J13 は 0.036）。
    visits 情報が無い解析結果では床をかけない。

    トップ1でなく複数返すのは、ノイズ手が gain 1位に立って本物を影に隠すため
    （`TSUMEGO_GAIN_RESCUE_MAX_CANDIDATES` のコメント参照）。ここで返した手を**そのまま
    採用してはいけない**。呼び出し側が全員を同深さ検証（`_verified_choice`、マージンは
    rescue_margin）で測り、裏づけの取れた最良の手だけを採用する。
    """
    if chosen is None or not chosen.get("ownership") or not root_ownership or not stones:
        return []
    contender_moves = {c["move"] for c in contenders}
    chosen_gain = tsumego_ownership_gain(root_ownership, chosen["ownership"], stones, board_size, player_sign)
    top_visits = max((c.get("visits", 0) for c in candidates), default=0)
    visit_floor = min_visit_ratio * top_visits if top_visits and min_visit_ratio > 0 else 0
    scored = []
    for cand in candidates:
        if cand["move"] in contender_moves or not cand.get("ownership"):
            continue
        if cand.get("visits", 0) < min_visits:
            continue
        if cand.get("visits", 0) < visit_floor:
            continue
        gain = tsumego_ownership_gain(root_ownership, cand["ownership"], stones, board_size, player_sign)
        if gain <= chosen_gain + rescue_margin:
            continue
        scored.append((gain, cand))
    scored.sort(key=lambda item: -item[0])
    return [cand for _gain, cand in scored[:max_candidates]]


def tsumego_speculation_plan(
    candidate_moves,
    eligible,
    chosen,
    score_best,
    root_ownership,
    stones,
    board_size,
    player_sign,
    min_visits,
    min_visit_ratio,
    points_epsilon,
    rescue_margin=TSUMEGO_GAIN_RESCUE_MARGIN,
    include_rescue=True,
    include_ko_screen=True,
):
    """後段（救済・コウ経路検査）が撃つことになりそうな子局面クエリの温めプランを返す。

    **判定には一切使わない**読み取り専用の純関数。返した手は同一条件・低優先度で
    先回り解析され結果は捨てられる（実クエリが同一条件で再クエリするとエンジン側
    キャッシュで 0.1〜0.3 秒＝実測 2026-08-03 の QUERY:462/480）。ミスしても実クエリが
    従来どおりコールドで走るだけで、着手判定への影響は構造的にゼロ。

    救済の最終リスト（`tsumego_rescue_candidates`）は「検証後の選択手」の gain を閾値に
    使うため発火時点では決まらないが、検証後の選択手は {chosen, score_best, challengers}
    のどれかなので、**その中で gain 最小のものをアンカー**に計算すれば上位集合になる
    （閾値が最小＝候補が最多。cap も +1 して縁を保険する）。

    コウ経路検査の対象は最終選択手（＋格下げ時の対抗馬）だが、実測で最終選択手はほぼ
    chosen か score_best なので、その2手（同一なら1手）を検査と同一条件
    （`TSUMEGO_KO_REGION_UNTIL_DEPTH`・`TSUMEGO_KO_SCREEN_WIDE_ROOT_NOISE`）で温める。
    ガード外の選択手は検査されない（`tsumego_class_screen_applies`）ので温めない。

    `rescue_margin` は実救済呼び出し（`select_tsumego_move` 経路、ユーザー設定
    `gain_rescue_margin`）と**必ず同じ値を渡すこと**。既定 `TSUMEGO_GAIN_RESCUE_MARGIN` と
    ずれると、閾値が実クエリよりプラン側で高くなるケース（ユーザー設定が既定より小さい等）で
    実救済が撃つ候補をプランが温めず、「温め集合は実救済リストの上位集合」という不変条件が
    破れる（精度への影響は無いが温め漏れでキャッシュがコールドのままになる）。

    要素は {"move", "until_depth", "wide_root_noise"}。None は「本譜と同じ既定」
    （`_start_region_root` と同じ意味論）。
    """
    if chosen is None or score_best is None or not stones or not root_ownership:
        return []
    plan = []
    if include_rescue:
        anchors = [chosen, score_best]
        if chosen["move"] != score_best["move"] and tsumego_needs_score_best_verify(
            chosen, score_best, points_epsilon
        ):
            anchors += tsumego_score_best_challengers(
                chosen, eligible, score_best, root_ownership, stones, board_size, player_sign, min_visit_ratio
            )
        with_gain = [
            (tsumego_ownership_gain(root_ownership, a["ownership"], stones, board_size, player_sign), a)
            for a in anchors
            if a.get("ownership")
        ]
        if with_gain:
            anchor = min(with_gain, key=lambda item: item[0])[1]
            for cand in tsumego_rescue_candidates(
                candidate_moves,
                tsumego_gain_contenders(eligible, score_best, min_visit_ratio),
                anchor,
                root_ownership,
                stones,
                board_size,
                player_sign,
                min_visits,
                rescue_margin=rescue_margin,
                max_candidates=TSUMEGO_GAIN_RESCUE_MAX_CANDIDATES + 1,
            ):
                plan.append({"move": cand["move"], "until_depth": None, "wide_root_noise": None})
    if include_ko_screen and tsumego_class_screen_applies(chosen, eligible):
        for cand in {c["move"]: c for c in [chosen, score_best]}.values():
            plan.append(
                {
                    "move": cand["move"],
                    "until_depth": TSUMEGO_KO_REGION_UNTIL_DEPTH,
                    "wide_root_noise": TSUMEGO_KO_SCREEN_WIDE_ROOT_NOISE,
                }
            )
    return plan


# 段階3（前倒し投機）の発火閾値: root リージョン解析の visits 合計がこの割合に達したら
# Game 側ウォッチャが温め集合を発行する（スペック 2026-08-03-tsumego-stage3-early-speculation）。
# 実測 2026-08-03（Task 4a）: 唯一の PARTIAL 報告点の visits は position-dependent にばらつき
# （990v=0.55 に対し M@4 903v・V2@2 708v は届かず、独立試行(run1) 1/3 しか発火しない）。
# 実測 2026-08-03（Task 4b・A/B、各ケース独立試行3プロセス）: 0.35（630v）にすると M@4/O@2/V2@2
# とも 3/3 発火（V2@2 は 0.55 でも run 間分散で 708〜1233v とばらつき偶発的に 1/3 発火することは
# あるが、630v は 9/9 で安定して届く）。**主指標は正味秒（analyse+generate＝ユーザー体感時間）**:
# 3ケースとも改善（M@4 -0.57s・O@2 -0.33s・V2@2 -0.80s）。root ウォール単体（analyse 秒）は
# O@2/V2@2 で改善、M@4 だけ n=3 で +0.30s・n=6（0.35側のみ追加測定）で +0.20s に縮小する
# 再現性のある実効果（発火率が 0/3→6/6 と最大に増えたケースで、同時投機クエリの増加分だけ
# root が GPU を分け合う）。ただし劣化ゲート（+0.3s 超）には一度も抵触せず、generate 短縮が
# これを上回るため正味は改善。0.35 を採用（Task 4b 報告: .superpowers/sdd/
# 2026-08-03-tsumego-stage3-early-speculation/task-4b-report.md、追記3）
TSUMEGO_EARLY_SPECULATION_ROOT_FRACTION = 0.35


def tsumego_early_speculation_items(candidate_moves, root_ownership, stones, board_size, player_sign, settings):
    """root 部分結果のスナップショットから前倒し温め集合を返す純関数（判定には一切使わない）。

    集合 = 検証バッチ本体（仮 chosen・目数最善・挑戦者。実検証と同一条件＝untilDepth 既定・
    wRN 既定・ownership=True で撃たれる）＋ 段階1+2 の温め集合（`tsumego_speculation_plan`）。
    仮選択は最終 1800visits と別物になりうるが、ずれた分はミス（捨てるだけ）で安全。
    設定キーと既定値は `_generate_move` の抽出と同一に保つこと（ずれると温め条件が実クエリと
    合わずキャッシュ全ミスになる）。
    """
    settings = settings or {}
    max_points_behind = settings.get("max_points_behind", 2.0)
    gain_epsilon = settings.get("gain_epsilon", 0.3)
    min_visits = settings.get("min_visits", 10)
    min_visit_ratio = float(settings.get("gain_min_visit_ratio", TSUMEGO_GAIN_MIN_VISIT_RATIO))
    points_epsilon = float(settings.get("points_epsilon", TSUMEGO_POINTS_EPSILON))
    rescue_margin = float(settings.get("gain_rescue_margin", TSUMEGO_GAIN_RESCUE_MARGIN))
    chosen = select_tsumego_move(
        candidate_moves, root_ownership, stones, board_size, player_sign,
        max_points_behind, gain_epsilon, min_visits, min_visit_ratio, points_epsilon,
    )
    if chosen is None:
        return []
    eligible = tsumego_eligible_candidates(candidate_moves, max_points_behind, min_visits)
    score_best = tsumego_score_best(eligible)
    items = []
    if score_best is not None:
        verify_moves = [chosen["move"]]
        if score_best["move"] not in verify_moves:
            verify_moves.append(score_best["move"])
        if chosen["move"] != score_best["move"] and tsumego_needs_score_best_verify(chosen, score_best, points_epsilon):
            for cand in tsumego_score_best_challengers(
                chosen, eligible, score_best, root_ownership, stones, board_size, player_sign, min_visit_ratio
            ):
                if cand["move"] not in verify_moves:
                    verify_moves.append(cand["move"])
        items += [{"move": m, "until_depth": None, "wide_root_noise": None} for m in verify_moves]
    items += tsumego_speculation_plan(
        candidate_moves, eligible, chosen, score_best, root_ownership, stones, board_size, player_sign,
        min_visits, min_visit_ratio, points_epsilon, rescue_margin=rescue_margin,
        include_rescue=settings.get("gain_verify", True),
        include_ko_screen=settings.get("tie_ko_screen", True),
    )
    # 現状の3経路（検証バッチ／救済／コウ検査）は構成上ここで衝突しない
    # （verify_moves は contenders 由来、rescue は `tsumego_rescue_candidates` が
    # contenders を除外、ko_screen は条件（until_depth/wRN）が別）が、温め集合を
    # 足すときに同一 (move, until_depth, wide_root_noise) を二重発行しないための
    # 安全網としてこの重複排除は残す
    seen, deduped = set(), []
    for item in items:
        key = (item["move"], item["until_depth"], item["wide_root_noise"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def select_tsumego_move(
    candidates,
    root_ownership,
    stones,
    board_size,
    player_sign,
    max_points_behind,
    gain_epsilon=0.3,
    min_visits=10,
    gain_min_visit_ratio=TSUMEGO_GAIN_MIN_VISIT_RATIO,
    points_epsilon=TSUMEGO_POINTS_EPSILON,
):
    """目数ガードを通した候補から ownership gain 最大の手を返す。選べなければ None。

    詰碁の正解判定は対象石群の死活で決まるが KataGo の目的関数は盤全体の目数であり、
    この不一致が誤答の主因になる（実測: 目数では誤答手が上位、ownership では正解手が上位）。
    目数ガードは「gain は大きいが大損する手」を弾くためのもので、最善手からの相対で見る
    （詰碁では最善手自体が目数を損することがあるため、絶対値では判定できない）。

    gain 差が gain_epsilon 以内の手は同着として扱い、目数の少ない方を選ぶ。root の時点で
    対象石が既に決着している局面（KataGo が勝ちを読み切っている＝解答の途中では普通に起きる）
    では正解手でも gain が動かず、上位手の gain 差が ±0.03 のノイズに埋もれて選択が
    コイン投げになるため（実測 2026-07-29、4 run 中1回で誤答手を選択）。

    その目数も points_epsilon 以内で並ぶなら「同着バンド」として扱い、visits 最多
    （KataGo の principal variation）を選ぶ。

    詰碁の正解順序 無条件 > コウ の裁定（コウ経路の格下げ）はここではやらない。かつては
    このバンド内だけで格下げしていたが、コウで殺す手の gain は「コウに勝つ前提」の実信号で
    バンドから抜け出してしまう（実測 case M 2026-07-30: gain +1.9 で単独首位）ため、
    呼び出し側が選択の最後に成功クラス全体へ適用する（`tsumego_declass_choice`）。

    visits タイブレークは複数の手が同じ死活結果に到達する局面向け。目数差もノイズになり、コイン投げの先が
    アプリの解答樹に無い「正しい別解」だと不正解になる（実測 case J 2026-07-30: N10/N11 が
    gain・目数とも 0.02 差で並び N11 を選択。両手とも殺しは成立しており 8000visits でも
    分離不能）。解答樹の本線は KataGo の本命手と一致しやすいので visits に寄せる。
    別解自体は原理的に防げないため、これは的中率を上げるヒューリスティック。

    min_visits 未満の手は候補から外す。1visit の手の ownership・スコアは探索結果ではなく
    NN の生評価1回で、gain が実手の10〜100倍のノイズになる（実測 2026-07-30: 探索済みの手が
    +0.00〜+0.06 のところ 1visit の手が +0.55／+1.19 で競り勝ち、-16.5目の手を打った）。
    目数ガードより前に落とすのは、1visit の楽観的なスコアが best_loss を押し下げて
    ガードを不当に狭めるのも防ぐため。全候補が min_visits 未満なら（＝解析がほとんど
    進んでいない）フィルタせず従来どおり全候補で判断する。

    さらに gain で目数最善手を覆せるのは、その手と探索の深さが比較できる候補だけに限る
    （`gain_min_visit_ratio`。理由と実測は `TSUMEGO_GAIN_MIN_VISIT_RATIO` のコメント参照）。
    """
    band = _tsumego_scored_band(
        candidates,
        root_ownership,
        stones,
        board_size,
        player_sign,
        max_points_behind,
        gain_epsilon,
        min_visits,
        gain_min_visit_ratio,
        points_epsilon,
    )
    if not band:
        return None
    return max(
        band,
        key=lambda scored_move: (
            scored_move[2].get("visits", 0),
            scored_move[1],
            scored_move[0],
        ),
    )[2]


def _tsumego_scored_band(
    candidates,
    root_ownership,
    stones,
    board_size,
    player_sign,
    max_points_behind,
    gain_epsilon,
    min_visits,
    gain_min_visit_ratio,
    points_epsilon,
):
    """select_tsumego_move の最終同着バンドを (gain, -pointsLost, cand) のリストで返す"""
    if not candidates or not root_ownership or not stones:
        return []
    eligible = tsumego_eligible_candidates(candidates, max_points_behind, min_visits)
    contenders = tsumego_gain_contenders(eligible, tsumego_score_best(eligible), gain_min_visit_ratio)
    scored = [
        (tsumego_ownership_gain(root_ownership, c["ownership"], stones, board_size, player_sign), -c["pointsLost"], c)
        for c in contenders
    ]
    if not scored:
        return []
    best_gain = max(scored_move[0] for scored_move in scored)
    finalists = [scored_move for scored_move in scored if best_gain - scored_move[0] <= gain_epsilon]
    best_points = max(scored_move[1] for scored_move in finalists)
    return [scored_move for scored_move in finalists if best_points - scored_move[1] <= points_epsilon]


def tsumego_selection_band(
    candidates,
    root_ownership,
    stones,
    board_size,
    player_sign,
    max_points_behind,
    gain_epsilon=0.3,
    min_visits=10,
    gain_min_visit_ratio=TSUMEGO_GAIN_MIN_VISIT_RATIO,
    points_epsilon=TSUMEGO_POINTS_EPSILON,
):
    """最終同着バンドの候補 dict を返す。generate_move がコウ検査（tie_ko_screen）の対象を知る入口。

    バンドが2手以上のときだけコウ検査（候補1つあたりリージョン解析1本）を走らせるための
    事前照会なので、select_tsumego_move と同じ計算を共有する（結果は決定的に一致する）。
    """
    return [
        scored_move[2]
        for scored_move in _tsumego_scored_band(
            candidates,
            root_ownership,
            stones,
            board_size,
            player_sign,
            max_points_behind,
            gain_epsilon,
            min_visits,
            gain_min_visit_ratio,
            points_epsilon,
        )
    ]


def tsumego_needs_score_best_verify(chosen, score_best, points_epsilon=TSUMEGO_POINTS_EPSILON):
    """目数最善でない選択手に同深さ検証（gain 覆しの裁定）が必要かを返す。

    検証が要るのは「目数を本当に犠牲にして gain で覆す」選択だけ。目数差が
    points_epsilon 以内の選択は同着バンドの visits タイブレークで、「gain が良いから
    覆す」ではなく「等価なので PV に寄せる」判断なので検証の対象外。等価な2手は
    検証でも margin(0.3) を超えて分離できず（実測 case J: N10 +43.97 vs N11 +43.92 の
    差 +0.05）、無条件に検証にかけると必ず却下 → 目数最善へ巻き戻しになり、
    同着タイブレークが丸ごと無効化される（2026-07-30 GUI 実測で再発）。
    """
    return chosen["pointsLost"] - score_best["pointsLost"] > points_epsilon


# gain 覆しの同深さ検証にかける挑戦者の上限。**救済の `TSUMEGO_GAIN_RESCUE_MAX_CANDIDATES` と
# まったく同じ理由**（gain 1位のノイズ手が本物を影に隠す）で、こちらもトップ1指名にしてはいけない。
TSUMEGO_SCORE_BEST_MAX_CHALLENGERS = 3


def tsumego_score_best_challengers(
    chosen,
    eligible,
    score_best,
    root_ownership,
    stones,
    board_size,
    player_sign,
    min_visit_ratio,
    max_candidates=TSUMEGO_SCORE_BEST_MAX_CHALLENGERS,
):
    """gain 覆しの同深さ検証にかける挑戦者列（選択手を先頭に、残りは gain 降順の contenders）。

    選択手（＝gain 争いの勝者）だけを挑戦者にすると、**gain 1位がノイズ手だった run で
    2位以下の本物が検証の機会を失い、incumbent の目数最善に巻き戻る**。救済側は case F2 で
    同じ失敗を踏んで複数候補に直してある（`TSUMEGO_GAIN_RESCUE_MAX_CANDIDATES`）のに、
    こちらは1手のままだった。

    実測 case W（2026-08-01・13路右下・枠なし・黒は守り方。正解 H1＝コウで黒生き）:

        当たり run  L1 の visit比 0.43〜0.48 → 深さゲート外 → gain 首位は正解 H1 → 検証 → H1
        外れ run    L1 の visit比 **0.53〜0.58** → 深さゲート内 → gain 首位が L1(g+4.63) に
                    入れ替わる（H1 は g+0.66 で2位）→ 検証 L1 -13.85 vs 目数最善 J1 -12.54 で
                    却下 → **incumbent の J1 に巻き戻り、H1 は一度も測られない** → 誤答 J1

    L1 は v95 前後の浅い候補で、gain の片側ノイズ（`TSUMEGO_GAIN_MIN_VISIT_RATIO` のコメント
    参照）が乗ったまま深さゲートの境界をまたぐ。閾値では分離できない（root 解析の visit 配分の
    分散そのもの）が、**同深さ検証は毎回正しく序列化する**（H1 -10.4〜-11.2 > J1 -12.5 > L1 -13.9）
    ので、2位以下も測れば本物が残る。これは case F2 で救済側が学んだのと同じ構図。

    ownership が無い候補（movesOwnership に載っていない）は gain を出せないので除く。
    """
    if score_best is None:
        return [chosen]
    contenders = tsumego_gain_contenders(eligible, score_best, min_visit_ratio)
    ranked = sorted(
        (c for c in contenders if c["move"] != score_best["move"] and c.get("ownership")),
        key=lambda c: -tsumego_ownership_gain(root_ownership, c["ownership"], stones, board_size, player_sign),
    )
    ordered = [chosen] + [c for c in ranked if c["move"] != chosen["move"]]
    return ordered[: max(1, max_candidates)]


def tsumego_class_screen_pool(chosen, eligible, max_candidates=TSUMEGO_TIE_KO_MAX_CANDIDATES):
    """コウ経路検査（クラスの裁定）にかける候補列: 選択手＋目数ガード内の対抗馬（visits 降順）。

    検査対象を同着バンド（gain 同着 ∩ 目数同着）に限っていた旧設計は case M（2026-07-30）で
    破れた: コウで殺す手の gain は L2/M3 の白石を「コウに勝つ前提」で取り切る**実信号**
    （同深さ検証でも +1.29 と裏づけられる）なので、gain がバンドの同着から抜け出して検査が
    走らず、検証・救済のどの経路もクラスを見ないまま採用してしまう。クラス（無条件 > コウ）は
    スコアの多寡ではなく到達局面の構造なので、成功している候補（目数ガード＝同じ成功クラスの
    proxy）全員が検査対象になる。上限は同着バンド検査と同じ `TSUMEGO_TIE_KO_MAX_CANDIDATES`。

    ただし**選択手が目数ガード外（eligible 非メンバー）のときは検査自体を成立させない**
    （pool は選択手のみ → 呼び出し側の「2手以上」条件で検査が走らない）。クラス裁定が意味を
    持つのは「スコアが同じ成功と見なす帯」の中だけで、帯の外から同深さ検証で拾った手
    （救済採用）は、スコアが嘘をつく枠なし局面（case G2 の圧縮）にいる。実測 case F2
    （2026-07-30）: 救済採用の正解 N11(pt+3.85、ガード外) が、応手が N9 に振れた run の
    PV の偶発コウ形で格下げされ、ガード内の clean な J10 — 同深さ検証 -18.8 で N11 -17.0 に
    負けている**失敗手** — に差し替わった。検証の実測をスコアの嘘で上書きしてはならない。
    """
    if not tsumego_class_screen_applies(chosen, eligible):
        return [chosen]
    rivals = sorted(
        [c for c in eligible if c["move"] != chosen["move"]],
        key=lambda c: -c.get("visits", 0),
    )
    return [chosen] + rivals[: max(0, max_candidates - 1)]


def tsumego_class_screen_applies(chosen, eligible):
    """クラス裁定（コウ経路検査）を走らせてよいか＝選択手が目数ガード内か。

    **「pool が2手以上か」を代わりに使ってはいけない**。それは2つの別々の状況を混同する:

      (a) 選択手がガード外（救済採用）→ 検査しない。スコアが嘘をつく枠なし局面から
          拾った手を、ガード内の「スコアだけ良い失敗手」で上書きしてはいけない
          （実測 case F2。`tsumego_class_screen_pool` の docstring 参照）
      (b) 選択手はガード内だが対抗馬が1手も居ない → **検査すべき**。むしろ
          「到達できる手が全部コウ」が最も純粋に成立する形で、コウ脱出
          （`_ko_escape_choice`）のトリガーそのもの

    旧実装は両方を `len(pool) >= 2` で落としていたため、root が1手に visits を集中させて
    eligible が1手に潰れた局面ではクラス裁定も脱出も丸ごと no-op になっていた
    （実測 2026-07-31 case T: eligible=[J2] のみ。J2 はコウ経路で正解 L1（セキ＝clean）は
    目数ガード外に居たので、脱出さえ走れば prior 2位で拾えた）。
    """
    return any(c["move"] == chosen["move"] for c in eligible)


def tsumego_declass_choice(chosen, pool, ko_routes, points_epsilon=TSUMEGO_POINTS_EPSILON):
    """選択手がコウ経路なら、pool の clean な対抗馬（visits 最多、次いで目数）に格下げする。

    詰碁の正解順序 無条件 > コウ の適用。gain・目数・同深さ検証はすべて「コウに勝った」
    前提のスコアを含むためクラスを分離できず（実測 case K: 0.1 目差 / case M: 検証 +1.29 で
    コウ側を追認）、分離できるのは到達局面の構造検出（ko_routes）だけ。全員コウ経路
    （＝同じクラス）や clean な対抗馬が居ない場合は選択手を維持する。

    **ただし格下げ先は同着バンド（`points_epsilon`）内に限る**。クラス裁定は同着の裁定で
    あって、実測の目数差を覆す権限は無い。「無条件」は「詰碁と無関係で何も起きないので
    自明に clean」でも成立してしまい、**答えがコウの詰碁では ply1 に成否が現れない**ので
    格下げ先が本物かを ownership で検算することもできない（実測 case R 2026-07-31、13路上辺
    枠なし・正解 G13→白 J12→黒 J13 のコウ: 同深さ800visits の全リージョン石 ownership は
    正解 G13 +0.86/+0.97 に対し誤答 D8 +1.32/+2.34 と**誤答のほうが高く**、相手石は全候補で
    −0.55〜−0.72＝どの手でも白は生きている。`tsumego_ko_escape_accepts` を流用しても
    D8 は素通りする）。

    符号が一貫している唯一の指標は目数だった。格下げが正しかった実測4ケースは格下げ先が
    例外なく目数で**優る**（K −0.05 / L −0.11 / M −0.57 / P −0.03）のに対し、case R の D8 は
    +0.52 劣る。無条件の正解がコウ手より目数で下に出るのは「コウに勝った前提」の下駄ぶん
    （実測 case O の同深さ ownership で 0.10）なので、同着バンド幅で足りる。
    """
    if chosen["move"] not in ko_routes:
        return chosen
    clean = [
        c
        for c in pool
        if c["move"] not in ko_routes and c["pointsLost"] - chosen["pointsLost"] <= points_epsilon
    ]
    if not clean:
        return chosen
    return max(clean, key=lambda c: (c.get("visits", 0), -c["pointsLost"]))


def tsumego_declass_confirmed(per_stone, threshold=TSUMEGO_SUCCESS_OWNERSHIP):
    """格下げ先が本当に「無条件で解いた手」かを成否の絶対 ownership（1子平均）で確かめる。

    `tsumego_declass_choice` が要求するのは「clean であること」と「目数同着バンド内であること」
    だけだが、**「無条件」は「攻めないので何も起きず自明に clean」でも成立する**。case R は
    その非解が目数で劣ったので同着バンドで塞げた。**非解が目数でむしろ優る**局面は塞げない。

    実測 case V（2026-07-31、13路右上・枠あり・黒は攻め方。正解 L12＝コウ/最終セキで白の
    無条件生きを防ぐ形、旧実装は K10 へ格下げして白が無条件で生きた）:

        目数        K10 -0.33 ＜ L12 -0.29（格下げ先のほうが 0.04 良い＝バンド 0.25 の内側）
        役割石      L12 -0.99/-1.00 ・ K10 **-1.00/-1.00**（同深さ800visits・相手石7子・2run）

    ＝格下げ先は白を殺していない。`select_tsumego_move` 単体は正解 L12 を選んでおり
    （`frame_validity_probe.py` で確認）、差し替えていたのは格下げだけだった。

    格下げが正しかった実測4ケースの格下げ先は、同じ尺度で例外なく成立している:

        K C13 +0.99/子（攻め方・相手石8子）   L J6 +0.99/子（攻め方・15子）
        M K1  +0.98/子（守り方・自石8子）     P J1 +0.99/子（攻め方・9子）

    採るべき +0.98 と落とすべき -1.00 の間に約 2.0 の空白があり、閾値は成功判定と同じ
    `TSUMEGO_SUCCESS_OWNERSHIP`（1子平均 0.5）がその中間に入る。

    **答えがコウの詰碁では正解も ply1 では成立しない**（case V の L12 も -1.00）が、この判定は
    格下げ**先**にしか課さないので、そのときは「格下げしない＝コウを維持する」に倒れる。
    格下げ先の成否だけを見るのが肝で、両者を比べる相対判定にすると case R のように
    **非解のほうが高く出る**（全リージョン石で 正解 +0.86 < 誤答 +1.32）。

    **役割が読めない枠なし盤でもこの確認は要る**。旧実装は `solver_attacks is None` で確認を
    丸ごとスキップしていた（＝バンドだけで格下げしていた）が、それは case R が「非解は目数で
    劣る」形だったから成立していただけで、**枠なしでも非解が目数で優る**局面がある。

    実測 case W（2026-08-01、13路右下・**枠なし**・黒は守り方。正解 H1＝白 G1 → 黒 K1 のコウで
    黒生き、旧実装は J1 へ格下げして黒が無条件死。E2E 3/3 で決定的）:

        目数        J1 +1.94 ＜ H1 +2.20（格下げ先のほうが 0.26 良い＝目数最善なのでバンド内）
        自石(7子)   H1 **+0.51/+0.35** ・ J1 **-0.22/-0.21**（同深さ800visits・2run）
        相手石(9子) H1 -0.83/-0.85 ・ J1 -0.92（守り方なので相手が生きるのは正常）

    ＝格下げ先 J1 は「clean だが黒が死ぬ」＝詰碁の順序で**最下位の失敗クラス**で、コウの H1 の
    下にいる。役割が読めないので測る尺度は `tsumego_success_ownership` の役割不明ヘッジ
    （自石・相手石の1子平均の**小さいほう**）＝ J1 は -0.92 で閾値 0.5 に遠く届かない。

    ヘッジが枠なしで妥当なのは、外し方が「格下げしない＝コウを維持」に倒れるから（守り方の
    正解が無条件生きなら相手も生きているので min は負に振れ、確認が通らず格下げを見送る）。
    格下げが正しかった実測4ケースは**全部枠あり**（役割が読めるので min ではなく役割石で測る）
    なので、この保守側への倒れが既存の正解を壊さないことは E2E 全ケースで確認する。

    測れなかった（`per_stone is None`＝ownership が無い／石が1つも無い）ときだけ確認手段が
    無いので従来動作（バンドのみ）を維持する。
    """
    if per_stone is None:
        return True
    return per_stone >= threshold


# 到達局面のクラス（小さいほど上位）。**順序の中身は役割で読み替えるが、失敗が最下位なのは共通**:
#
#     攻め方  無条件に殺す > コウ > （セキ）> **相手が無条件で生きる＝失敗**
#     守り方  無条件に生きる > セキ > コウ > **自石が無条件で死ぬ＝失敗**
#
# 成否は役割石（攻め方＝相手石／守り方＝自石）の1子平均 ownership で測るので、クラスの計算自体は
# 役割に依存しない（`tsumego_role_stones` が役割を吸収している）。
TSUMEGO_CLASS_UNCONDITIONAL = 0
TSUMEGO_CLASS_KO = 1
TSUMEGO_CLASS_FAILED = 2


def tsumego_result_class(is_ko, succeeds):
    """到達局面のクラスを返す（`TSUMEGO_CLASS_*`、小さいほど上位）。

    コウ経路で**かつ**成立していると読めた手は「コウ」に置く（`TSUMEGO_CLASS_KO`）。
    詰碁の順序で「無条件」を名乗れるのは構造的にコウが現れない手だけで、コウ手のスコアや
    ownership は「コウに勝った前提」で高く出る（実測 case O: コウの B12 +41.95 > 正解 A11 +41.85）
    ため、成立の読みでクラスを繰り上げてはいけない。
    """
    if is_ko:
        return TSUMEGO_CLASS_KO
    return TSUMEGO_CLASS_UNCONDITIONAL if succeeds else TSUMEGO_CLASS_FAILED


def tsumego_class_screen_all_ko(pool, ko_routes):
    """検査した pool が全員コウ経路か＝コウ脱出（`_ko_escape_choice`）のトリガー。

    脱出の前提は「到達できる手が全部コウなら、無条件の正解はプールの外にいる」（case O）。
    **「格下げしなかった」を代わりに使ってはいけない** — 目数で劣る clean 手が居るために
    格下げを断った場合（case R）は前提が偽で、成否と無関係な ownership で root policy の
    上位を拾って的外れな手に飛ぶ。格下げを断った理由を区別するための述語。
    """
    return all(c["move"] in ko_routes for c in pool)


def tsumego_ko_escape_applies(pool, ko_routes, solver_attacks=None):
    """コウ脱出（`_ko_escape_choice`）を走らせてよいか。

    素直な前提は `tsumego_class_screen_all_ko`＝「到達できる手が全部コウなら無条件の正解は
    プールの外」。clean な対抗馬が居るのに格下げを断った場合（目数同着バンドの外＝case R）は
    その前提が偽なので脱出しない、というのが従来の裁定だった。

    **その「前提が偽」の推論は攻め方の話でしかない**。「clean なのに目数で劣る手は詰碁を
    解いていない」が成り立つのは、成功＝相手を殺す＝目数が増える、のとき。守り方の正解が
    セキだと clean のまま目数で必ず劣る（地は0目・相手も生きる）ので、この推論は正解を
    「詰碁と無関係な手」と誤認する。実測 case T（黒が守り・正解 L1＝セキ）: 対抗馬 N4 が
    ko 検出の揺れで clean と読まれた run だけこの分岐に落ち、脱出が走らず誤答 J2 が残った
    （4run 中1回。他の3run は N4 もコウ経路と読まれて all_ko → 脱出 → 正解 L1）。

    そこで**役割が分かっているなら脱出を走らせる**。誤爆しないのは、脱出の採否が役割ごとの
    石（攻め方=相手石／守り方=自石）の同深さ ownership で決まるから: 答えが本当にコウの詰碁
    では clean な候補は成功しないので検証で落ちる（実測 case T の同深さ800visits・自石12子:
    正解 L1 +11.97 に対し失敗する clean 手は -11.93＝24 の空白）。case R がこの安全弁を
    使えなかったのは**枠なしで役割が読めず**、全リージョン石の合計では成否が分離できなかった
    ため（正解のコウ +0.86 < 誤答の clean +1.32）。役割不明の局面は従来どおり脱出しない。
    """
    return tsumego_class_screen_all_ko(pool, ko_routes) or solver_attacks is not None


# コウ一色バンドからの脱出。選択手も目数ガード内の対抗馬も**全部**コウ経路だったとき、その事実
# 自体が「無条件の正解は候補プールの外にいる」という信号になる（詰碁の正解順序は 無条件 > コウ
# なので、無条件の手があるならそれが答え）。
#
# 実測 case O（2026-07-31、13路左上・黒番初手。正解 A11 に対し AI は B12 を打ち、白 A11 でコウに
# されて不正解）: root 1800visits の visit 配分は B12 1172 / C10 622 で、**残り46手はすべて v1**。
# 正解 A11 は root を 12000visits にしても v1 のまま＝深さでは絶対に届かない。原因は root の
# value 推定が約29目ずれていること:
#
#   A11  root 1visit の評価      pt +28.74  白石 own -7.03（＝白は生き）
#   A11  子局面を独立に 1800v    lead +11.53  白10子すべて +0.99（＝白は全滅）
#
# この 1visit の数字で min_visits(10)・目数ガード(best+2.0)・gain・救済・コウ検査プールの
# すべてから締め出されるため、選択パイプラインのどの経路にも A11 は入れない。
#
# 探す先は root policy の上位。実測 prior は B12 .68 / C10 .20 / B13 .043 / C13 .011 /
# A11 .0076-.0091 / A8 .0008 / **残り42手すべて .0001（NN の下限）** で、正解 A11 は 2/2 run とも
# 5位で固定。value は壊れていても policy は「読む価値のある手」を正しく挙げている。下限手との間に
# 10倍近い崖があるので、prior の下限と本数上限で「未検査だが policy が認めた手」だけを拾える。
TSUMEGO_KO_ESCAPE_MAX_CANDIDATES = 4
TSUMEGO_KO_ESCAPE_MIN_PRIOR = 0.001

# 脱出候補の採用条件は「incumbent を**上回る**」ではなく「tolerance 超えて下回らない」。
# コウ手のスコアは「コウに勝った前提」で出るので無条件の正解よりむしろわずかに高い
# （実測 case O の同深さ 800visits: コウの B12 +9.95 / C10 +9.94 に対し無条件の正解 A11 +9.91）。
# 既存の覆し（`tsumego_override_confirmed`: gain_verify_margin=0.3 超えで上回ること）をそのまま
# 使うと正解が却下される。順序を決めるのはスコアではなくクラス（無条件 > コウ）で、スコアは
# 「その手で本当に詰碁が成立しているか」の確認にだけ使う。失敗する clean 手は同じ尺度で
# -9.98〜-10.00（差 20）に落ちるので 0.5 で十分に分離できる。
#
# この非対称性が安全弁でもある: 答えが本当にコウの詰碁（case E/L/M）では、clean な候補は
# 詰碁が成立しないので ownership 検査を通らず、脱出は何もせずコウを維持する。
TSUMEGO_KO_ESCAPE_TOLERANCE = 0.5


def tsumego_ko_escape_candidates(
    candidates,
    screened_moves,
    min_prior=TSUMEGO_KO_ESCAPE_MIN_PRIOR,
    max_candidates=TSUMEGO_KO_ESCAPE_MAX_CANDIDATES,
):
    """コウ経路検査を通っていない候補のうち、root policy が認めた上位手を prior 降順で返す。

    root 探索の visits・pointsLost・gain は当てにできない（それらが壊れているから正解が
    漏れている）ので、**policy だけ**で絞る。ここで返した手を**そのまま採用してはいけない**。
    呼び出し側が1本ずつ子局面を同深さで解析し、「clean かつ詰碁が成立している」ことを
    確かめた手だけを採る（`TSUMEGO_KO_ESCAPE_MAX_CANDIDATES` のコメント参照）。
    """
    pool = [
        c
        for c in candidates
        if c.get("move")
        and c["move"] != "pass"
        and c["move"] not in screened_moves
        and c.get("prior", 0.0) >= min_prior
    ]
    pool.sort(key=lambda c: -c.get("prior", 0.0))
    return pool[: max(0, max_candidates)]


def tsumego_ko_escape_accepts(value, incumbent_value, tolerance=TSUMEGO_KO_ESCAPE_TOLERANCE):
    """脱出候補（clean）の同深さ ownership が、コウの選択手に tolerance 超えて劣らないか。

    不等号の向きに注意（`TSUMEGO_KO_ESCAPE_TOLERANCE` のコメント参照）。コウ手のほうが
    スコアは高く出るのが正常で、それでも無条件を採るのが詰碁の順序。

    **これは相対比較なので単独では使えない**。incumbent 自身が失敗している局面では全候補が
    横並びになって退化する（`tsumego_ko_escape_succeeds` 参照）。
    """
    return value >= incumbent_value - tolerance


def tsumego_ko_escape_succeeds(value, stone_count, threshold=TSUMEGO_SUCCESS_OWNERSHIP):
    """脱出候補が**実際に詰碁を解いているか**（役割石の1子平均 ownership の絶対判定）。

    脱出の採否を `tsumego_ko_escape_accepts` の相対比較だけに任せると、**incumbent 自身が
    失敗している局面で退化する**。相対条件は「incumbent に tolerance 超えて劣らないこと」
    なので、全員が同じくらい失敗していれば全員が合格になり、ノイズ幅の差で1手が「最良」に
    選ばれてしまう。

    実測 case F（2026-07-31、`frame_destroys_problem` 導入前の壊れた枠の盤・黒は守り方で
    自石10子）: 選択手 N8 −9.72 に対し policy 上位の J11 −9.82 / J10 −9.86 / N11 −9.90 /
    M12 −9.89 が**全部 tolerance 0.5 の内側**に並び、0.08 差で J11 が採用されて N8 が
    捨てられた（2/2 run。同深さ800visits で全候補が **1子平均 −0.97〜−0.99＝どれも詰碁を
    解いていない**、目数も −30目）。脱出は「無条件で成立する手を探す」機構なので、成立して
    いない手は相対値がどうであれ採ってはいけない。

    閾値は成功判定と同じ `TSUMEGO_SUCCESS_OWNERSHIP`（1子平均 0.5）。実測の分離幅は桁違いで、
    採るべき手（case O の正解 A11 +0.99/子 ・ case T の正解 L1＝セキ +1.00/子 ・ コウの
    incumbent B12/C10 +0.99〜+1.00）と落とすべき手（case O の失敗する clean 手 C13/B13
    −1.00/子 ・ case F の全候補 −0.97〜−0.99）の間に約 1.9 の空白がある。

    役割石が取れない（stone_count=0）ときは判定できない＝採用しない（incumbent 維持側に倒す）。
    """
    if not stone_count:
        return False
    return value / stone_count >= threshold


def tsumego_book_next_move(game):
    """回答帳の次手 (ヒットしたか, coords)。パスが記録されていれば (True, None)。

    白の応手が全 line から逸脱した／記録手の点が占有済み（認識ずれ）なら
    (False, None) ＝ 呼び出し側は従来パイプラインへ。毎手呼び直すので、白が
    記録の枝に戻れば再ヒットする（回答帳スペック§7）。解析クエリは使わない。
    """
    entry = getattr(game, "tsumego_book_entry", None)
    transforms = getattr(game, "tsumego_book_transforms", None)
    if not entry or not transforms:
        return False, None
    try:
        from katrain.core import tsumego_answer_book as answer_book
        from katrain.core.tsumego_solver_api import moves_from_game

        size = game.board_size
        if not isinstance(size, int):
            size = size[0]
        found, coords = answer_book.next_move(entry, transforms, moves_from_game(game), size)
        if not found:
            return False, None
        if coords is not None and any(m.coords == coords for m in game.stones):
            return False, None  # 認識ずれ等で占有点になっている＝記録が現盤に合わない
        return True, coords
    except Exception as e:
        try:
            game.katrain.log(f"tsumego_answer_book: 再生照合でエラー（{e}）", OUTPUT_DEBUG)
        except Exception:
            pass
        return False, None


def tsumego_book_status(game):
    """回答帳の再生状況（GUI バナー用）。"" / "playing" / "done" / "off"。

    "" は「この問題は回答帳に無い（＝通常の詰碁パイプライン）」。着手判定には使わず
    表示だけに使うが、"playing" の条件は `tsumego_book_next_move` と一致させる
    （占有ずれで再生できない局面を「解答中」と表示しないため）。解析クエリは使わない。
    """
    entry = getattr(game, "tsumego_book_entry", None)
    transforms = getattr(game, "tsumego_book_transforms", None)
    if not entry or not transforms:
        return ""
    try:
        from katrain.core import tsumego_answer_book as answer_book
        from katrain.core.tsumego_solver_api import moves_from_game

        size = game.board_size
        if not isinstance(size, int):
            size = size[0]
        status = answer_book.line_status(entry, transforms, moves_from_game(game), size)
        if status == "playing" and not tsumego_book_next_move(game)[0]:
            return "off"
        return status
    except Exception:
        return ""


@register_strategy(AI_TSUMEGO_SOLVER)
class TsumegoSolverStrategy(AIStrategy):
    """詰碁専用 死活ソルバ戦略（スペック 2026-08-01-tsumego-solver-design.md §9.1）。

    KataGo を使わず死活を厳密に解いて着手する。問題コンテキスト（Problem・型・region）は
    出題時に確定してセッションに保持し、以後の手番は局面だけ差し替えて解く。
    解けない盤・打ち切り・FAILED 裁定は現行 ai:tsumego へフォールバックする（G5）。
    """

    def generate_move(self) -> Tuple[Move, str]:
        started = time.time()
        try:
            return self._generate_move()
        finally:
            self.game.katrain.log(
                f"[{self.strategy_name}] 着手決定に {time.time() - started:.1f} 秒", OUTPUT_INFO
            )

    def _solver_settings(self) -> Dict:
        katrain = self.game.katrain
        try:
            settings = dict(katrain.config("tsumego_capture") or {})
        except Exception:
            settings = {}
        settings.update(self.settings or {})
        return settings

    def _solver_answer_rejected(self, coords, settings) -> bool:
        """ソルバの答えを KataGo の本命と突き合わせ、成立していなければ却下する。

        **「厳密解」は「その抽出した問題の厳密解」でしかない**。抽出が画面の詰碁と別問題に
        なっていても *解けてしまう* ので、出題前検算 `problem_is_hopeless`（FAILED を弾く＝
        追記10）では捕まらない。捕まえられるのはここだけ。

        実測 2026-08-09（回答帳 464 entry・420手順・1373判断の再現。spec
        `2026-08-09-tsumego-answer-book-replay-design.md` §9.5）: 曖昧さのない誤答13件は
        **全件がソルバ経路**で、13件すべて記録された正解手が KataGo の visits 順位0か1だった。
        13/13 が決定的に再現し、キャッシュを切っても変わらない（case AB のキャッシュ汚染では
        ない）。`solver_enabled=false` にすると 10/13 が手順まるごと正解に転じた。

        **キャッシュの追試は当時 `--no-solver-cache` で測っており、そのフラグは部分 no-op**
        （出題前検算しか cold にならず、手番ごとの solve は永続キャッシュを引いたまま）だった。
        修正後（2026-08-16）のハーネスで 13 件をケースごとに新規プロセスで cold/warm 対に
        走らせ直すと**判定 13/13 一致**で、キャッシュ汚染ではないという結論は変わらない
        （spec §9.5.1）。ただし「13/13 不一致」自体は今日のコードでは再現せず、**初手が正解に
        転じたのが 5/13・手順まるごと正解が 3/13**（キャッシュではなくソルバ側の変更ぶん）。

        判定は**役割石の同深さ ownership の絶対値**（`tsumego_success_ownership` >=
        `ko_success_ownership`）。誤答13件では ソルバ手 −0.92〜+0.44 / 記録手 +0.59〜+0.94 と
        1.5〜1.8 空いて分離する。

        **却下には「対抗馬が実際に成立していること」を要求する**（片側だけの絶対判定）。
        答えがコウ／セキで ply1 に成否が出ない局面では両方 < 閾値になり、そのときは却下しない
        ＝「ソルバの答えを残す」に倒れる。`tsumego_declass_confirmed`（格下げ先だけの絶対判定）
        と同じ非対称性で、これが安全弁になっている。

        **2段構え**にしてコストを抑える: 第1段はソルバ手だけを測り、成立していれば解析1本で
        抜ける（大半の手番はここで終わる）。成立していないと分かった手番だけ、第2段で KataGo
        本命を測る。**「ソルバ手が本命と違うとき」だけ測る案は不十分**だった — 実測 2026-08-09
        の誤答13件のうち3件（e6794025 / 22bfefd9 / bcccd4ca）は**ソルバ手が KataGo の visits
        最多手そのもの**で、それでも両方外れており、記録手は visits 2位に居た。
        """
        if not settings.get("solver_cross_check", True):
            return False
        try:
            if self.cn.analysis.get("root") is None:
                return False  # 解析がまだ無い＝ソルバの着手を解析待ちでブロックしない
            solver_gtp = Move(coords).gtp()
            ranked = [
                c["move"]
                for c in sorted(self.cn.candidate_moves, key=lambda c: -(c.get("visits") or 0))
                if c.get("move") and c["move"].lower() != "pass"
            ]
            challengers = [m for m in ranked[:TSUMEGO_SOLVER_CROSS_CHECK_CANDIDATES] if m != solver_gtp]
            if not challengers:
                return False
            ai_settings = dict(self.game.katrain.config(f"ai/{AI_TSUMEGO}") or {})
            threshold = float(ai_settings.get("ko_success_ownership", TSUMEGO_SUCCESS_OWNERSHIP))
            visits = int(ai_settings.get("gain_verify_visits", TSUMEGO_GAIN_VERIFY_VISITS))
            helper = TsumegoOwnershipStrategy(self.game, ai_settings)
            own_stones, opponent_stones = tsumego_region_stones_by_player(
                self.game.stones, self.game.region_of_interest, self.cn.next_player
            )
            solver_attacks = tsumego_solver_attacks(
                self.game.stones, self.game.region_of_interest, self.game.board_size, self.cn.next_player
            )
            if solver_attacks is None:
                # **ソルバモードは必ず枠なし盤**（`_do_tsumego_capture_apply` が `board = grid` で
                # 出題する）なので、リージョン境界線に壁石が無く `tsumego_solver_attacks` は
                # 常に None を返す。役割不明のヘッジ（自石・相手石の1子平均の**小さいほう**）は
                # **守り方の問題では必ず負に張り付く**（相手＝攻め方の石が生きているのが正常）ため、
                # 第1段が常に不成立・第2段も常に空になり、**守る詰碁ではこの安全網が原理的に
                # 発火しないまま毎手2〜3本の解析だけ走る**。
                # ソルバモードでは役割を盤から読む必要がない — 抽出した問題そのものが持っている。
                problem = getattr(self.game, "tsumego_solver_problem", None)
                problem_type = getattr(problem, "problem_type", None)
                if problem_type is not None:
                    from katrain.core.tsumego_problem import ProblemType

                    if problem_type == ProblemType.ATTACK:
                        solver_attacks = True
                    elif problem_type == ProblemType.DEFEND:
                        solver_attacks = False  # SEMEAI は従来どおり None（役割非依存のヘッジ）
            role_stones = tsumego_role_stones(own_stones, opponent_stones, solver_attacks)
            player_sign = self.cn.player_sign(self.cn.next_player)
            verdicts = {}

            def per_stone(move_gtp):
                verdict = verdicts.get(move_gtp)
                if verdict is None or verdict.get("ownership") is None:
                    return None
                return tsumego_success_ownership(
                    verdict["ownership"],
                    own_stones,
                    opponent_stones,
                    self.game.board_size,
                    player_sign,
                    solver_attacks,
                )

            # 第1段: ソルバ手だけ測る（解析1本）。成立していれば本命は測らない
            verdicts = helper._child_verdicts([solver_gtp], role_stones, player_sign, visits)
            own_solver = per_stone(solver_gtp)
            if own_solver is None or own_solver >= threshold:
                return False  # 測れない、または成立している＝ソルバの答えを尊重する
            # 第2段: 成立していないと分かった手番だけ、KataGo 本命に成立する手があるか見る
            verdicts.update(helper._child_verdicts(challengers, role_stones, player_sign, visits))
            succeeded = [(m, per_stone(m)) for m in challengers]
            succeeded = [(m, v) for m, v in succeeded if v is not None and v >= threshold]
            scope = (
                f"役割石{len(role_stones)}子"
                if solver_attacks is not None
                else f"自石{len(own_stones)}子・相手石{len(opponent_stones)}子の厳しいほう"
            )
            if not succeeded:
                self.game.katrain.log(
                    f"[{self.strategy_name}] KataGo 突き合わせ: ソルバ手 {solver_gtp} は"
                    f"{own_solver:+.2f}/子 で成立していませんが、本命 {', '.join(challengers)} も"
                    f"成立していないためソルバの答えを残します（{scope}・閾値{threshold}）",
                    OUTPUT_INFO,
                )
                return False
            best = max(succeeded, key=lambda x: x[1])
            # 測定済みの成立/不成立をフォールバック先へ引き継ぐ。この判定は「ソルバ手は解いて
            # いない・本命は解いている」を役割石 ownership で確定させた直後なのに、フォールバック
            # 先の ai:tsumego はそれを知らず**同じ不成立の手を目数最善として選び直す**ことがある
            # （実測 2026-08-13 回答帳リプレイ e6794025: C2 却下→ ai:tsumego が C2 を再選択、
            # 救済の全リージョン石スケールでは E2 との差 +0.48 < margin 1.0 で E2 を却下していた）
            measured = {solver_gtp: own_solver}
            measured.update({m: per_stone(m) for m in challengers})
            self._cross_check_measured = {"threshold": threshold, "values": measured}
            self.game.katrain.log(
                f"[{self.strategy_name}] KataGo 突き合わせ: ソルバ手 {solver_gtp} は {own_solver:+.2f}/子 で"
                f"成立していないのに、KataGo 本命 {best[0]} は {best[1]:+.2f}/子 で成立しています"
                f"＝抽出が画面の詰碁と別問題になっている疑いが濃いので、{AI_TSUMEGO} へ落とします"
                f"（{scope}・閾値{threshold}・同深さ{visits}visits）",
                OUTPUT_INFO,
            )
            return True
        except Exception as e:  # 突き合わせは安全網なので、失敗したらソルバの答えをそのまま使う
            self.game.katrain.log(
                f"[{self.strategy_name}] KataGo 突き合わせに失敗（{e}）。ソルバの答えをそのまま使います",
                OUTPUT_INFO,  # DEBUG だと debug_level 0 の常用ログから消え、安全網が死んでも気づけない
            )
            return False

    def _generate_move(self) -> Tuple[Move, str]:
        from katrain.core import tsumego_solver_api as solver_api

        katrain = self.game.katrain

        def logger(msg, level=None):
            katrain.log(msg, OUTPUT_ERROR if level == "error" else OUTPUT_INFO)

        rejected = False  # 突き合わせがソルバの答えを却下したか（下のパス分岐を塞ぐのに使う）
        self._cross_check_measured = None  # この手番の突き合わせの実測値（却下時のみ入る）
        book_hit, book_coords = tsumego_book_next_move(self.game)
        if book_hit:
            katrain.log(f"[{self.strategy_name}] 回答帳の記録手順から着手します", OUTPUT_INFO)
            return Move(book_coords, player=self.cn.next_player), "回答帳: 記録された正解手順"

        settings = self._solver_settings()
        session = getattr(self.game, "tsumego_solver_session", None)
        if session is None and settings.get("solver_enabled", True):
            session = solver_api.build_session_from_game(self.game, settings, logger)
            # 抽出失敗は False で記憶し、毎手の再抽出を避ける（局面は同じ問題のまま進むため）
            self.game.tsumego_solver_session = session if session is not None else False
        if session:
            session.sync_moves(solver_api.moves_from_game(self.game))
            # 同格の別解のタイブレーク用に KataGo の本命順と visits を渡す（§6.5.1-3。
            # 解析がまだ無ければ渡さない＝ソルバの着手を解析待ちでブロックしない）。
            # visits は証明ストア即答の同格差し替え（_prefer_ranked_gate_move）の決定性
            # ゲートに使う（拮抗した別解の入れ替えを防ぐ）
            session.move_ranker = None
            session.move_visits = None
            try:
                if self.cn.analysis.get("root") is not None:
                    order = {c["move"]: i for i, c in enumerate(self.cn.candidate_moves)}
                    session.move_ranker = lambda coords: order.get(Move(coords).gtp(), 10**6)
                    session.move_visits = {
                        Move.from_gtp(c["move"]).coords: c.get("visits", 0)
                        for c in self.cn.candidate_moves
                        if c.get("move") and c["move"].lower() != "pass"
                    }
            except Exception:
                pass
            coords, thoughts = session.generate()
            if coords is not None:
                if not self._solver_answer_rejected(coords, settings):
                    return Move(coords, player=self.cn.next_player), thoughts
                rejected = True
                # 却下は**この問題の間ずっと効かせる（sticky）**。却下の意味は「抽出が画面の詰碁と
                # 別問題」で、それは手ではなく問題の性質だから、次の手番で解き直しても同じ別問題を
                # 解く。毎手 solve → 突き合わせ3本 → フル ai:tsumego を繰り返すと1問が桁で遅くなる
                # （実測 2026-08-09: sticky 無しで最大 103.7 秒/問）
                self.game.tsumego_solver_session = False
                katrain.log(
                    f"[{self.strategy_name}] 以降この問題ではソルバを使いません（抽出が別問題の疑い）",
                    OUTPUT_INFO,
                )
                # 却下されたら下のフォールバックへ落とす。**パス分岐には入れない**
                # （thoughts は FALLBACK で始まらないので、そのまま進むとパスを打つ）
            elif not thoughts.startswith("FALLBACK"):
                return Move(coords=None, player=self.cn.next_player), thoughts  # パスが本手 / コウ待ち
        if not settings.get("solver_fallback", True) and not rejected:
            # `rejected` を除くのは、却下は「ソルバの答えが信用できない」という判断だから。
            # `solver_fallback=false` でここに落とすと**合法なソルバ手がパスに化け**、しかも
            # 却下は sticky なのでその問題の残り全手番がパスになる（改修前は coords があれば
            # 無条件 return だったのでこの経路は存在しなかった＝新規の退行）
            return Move(coords=None, player=self.cn.next_player), "ソルバ未解決（フォールバック無効のためパス）"
        katrain.log(f"[{self.strategy_name}] 現行 {AI_TSUMEGO} へフォールバックします", OUTPUT_INFO)
        fallback_settings = dict(katrain.config(f"ai/{AI_TSUMEGO}") or {})
        move, fallback_thoughts = TsumegoOwnershipStrategy(self.game, fallback_settings).generate_move()
        # 突き合わせが「不成立」と測定済みの手をフォールバックが選び直したら、測定済みの
        # 成立手（KataGo 本命の visits 上位）へ差し替える。発火条件は3つ全部＝(1) この手番の
        # 突き合わせが却下していて、(2) フォールバックの選択手がそのとき実測で閾値未満、
        # (3) 閾値以上と実測された対抗馬がいる。(3) は却下の成立条件なので実質 (1)+(2)。
        # 測っていない手を選んだ手番・突き合わせが走らなかった手番はビット単位で従来どおり
        measured = getattr(self, "_cross_check_measured", None) if rejected else None
        if measured and move.coords is not None:
            values, cc_threshold = measured["values"], measured["threshold"]
            move_value = values.get(move.gtp())
            successes = {m: v for m, v in values.items() if v is not None and v >= cc_threshold}
            # 差し替えは選択手が**積極的に失敗**（役割石を相手に取られている ≤ −閾値）と実測された
            # ときだけ。閾値近傍（未決着帯）は答えがコウ等で ply1 ownership が成否を運ばない局面
            # なので裁定しない（実測 2026-08-13 フルスイープ A/B: 「< 閾値」で発火させると
            # 125cac90 の正解 E1（コウ経路・−0.05/子）と 210cce8e の正解 D1（+0.20/子）を
            # 壊した。回復側 e6794025 の C2 は −0.60/子＝積極的失敗で、両帯は分離できる）
            if move_value is not None and move_value <= -cc_threshold and successes:
                best_gtp, best_value = max(successes.items(), key=lambda kv: kv[1])
                katrain.log(
                    f"[{self.strategy_name}] フォールバックの選択手 {move.gtp()} は突き合わせで"
                    f"{move_value:+.2f}/子＝不成立と実測済みのため、成立を実測済みの {best_gtp}"
                    f"（{best_value:+.2f}/子）へ差し替えます",
                    OUTPUT_INFO,
                )
                return (
                    Move.from_gtp(best_gtp, player=self.cn.next_player),
                    f"詰碁ソルバ: 突き合わせで成立を実測済みの {best_gtp}（{best_value:+.2f}/子）へ差し替え",
                )
        return move, fallback_thoughts


@register_strategy(AI_TSUMEGO)
class TsumegoOwnershipStrategy(AIStrategy):
    """詰碁用: 盤全体の目数ではなく対象石群の死活（ownership の変化量）で手を選ぶ"""

    def generate_move(self) -> Tuple[Move, str]:
        # 体感速度の調査用に所要時間を必ず出す（キャプチャ側の「枠の採否判定に X 秒」と同じ意図）
        started = time.time()
        self._speculative_nodes = []
        book_hit, book_coords = tsumego_book_next_move(self.game)
        if book_hit:
            self.game.katrain.log(f"[{self.strategy_name}] 回答帳の記録手順から着手します", OUTPUT_INFO)
            return Move(book_coords, player=self.cn.next_player), "回答帳: 記録された正解手順"
        try:
            return self._generate_move()
        finally:
            # 未消化の投機を掃除＝この後の新規ノード解析（priority 1000）とGPUを取り合わない
            self._cancel_speculation()
            self.game.katrain.log(
                f"[{self.strategy_name}] 着手決定に {time.time() - started:.1f} 秒", OUTPUT_INFO
            )

    def _generate_move(self) -> Tuple[Move, str]:
        self.wait_for_analysis()
        # 選択手のコウ経路検査（wRN=0・untilDepth=6・ownership 付き）の生解析を手番内で使い回す
        # ための memo（`_region_child_verdict` が **visits・wRN・untilDepth の3つとも同条件のとき
        # だけ** 再利用する）。判定側は case Y 以降 `TSUMEGO_VERDICT_UNTIL_DEPTH`(12) で撃つので
        # 現状この共有は成立せず、クラス格上げの incumbent 検証は解析1本を撃ち直す（深さの違う
        # 解析を混ぜると失敗手を「相手は死んだ」と読む地平線バグが戻るので、共有より正しさを取る）。
        # 手番をまたいで持ち越さない
        self._screen_root_memo = {}
        candidate_moves = self.cn.candidate_moves
        if not candidate_moves:
            self.game.katrain.log(f"[{self.strategy_name}] 候補手が無いためパスします", OUTPUT_INFO)
            return Move(coords=None, player=self.cn.next_player), "候補手が無いためパス"

        max_points_behind = (self.settings or {}).get("max_points_behind", 2.0)
        gain_epsilon = (self.settings or {}).get("gain_epsilon", 0.3)
        min_visits = (self.settings or {}).get("min_visits", 10)
        min_visit_ratio = float((self.settings or {}).get("gain_min_visit_ratio", TSUMEGO_GAIN_MIN_VISIT_RATIO))
        points_epsilon = float((self.settings or {}).get("points_epsilon", TSUMEGO_POINTS_EPSILON))
        stones = tsumego_gain_stones([s.coords for s in self.game.stones], self.game.region_of_interest)
        player_sign = self.cn.player_sign(self.cn.next_player)
        # 手番側が攻め方か守り方か。詰碁の正解順序は役割で逆転する（攻め: 無条件死 > コウ > セキ /
        # 守り: 無条件生き > セキ > コウ）ので、「成否を担っている石はどちらか」がこれで決まる。
        # 枠が読めなければ None＝従来どおり役割非依存で動く（`tsumego_solver_attacks` 参照）
        solver_attacks = tsumego_solver_attacks(
            self.game.stones, self.game.region_of_interest, self.game.board_size, self.cn.next_player
        )
        role_text = {True: "攻め方（相手を殺す）", False: "守り方（自石を生かす）", None: "不明（役割非依存で判定）"}[
            solver_attacks
        ]
        self.game.katrain.log(f"[{self.strategy_name}] 手番側の役割: {role_text}", OUTPUT_DEBUG)
        # 同深さ検証（score_best 覆し・救済）の役割石ブロック用コンテキスト（`_verified_choice` 参照）
        _ctx_own, _ctx_opp = tsumego_region_stones_by_player(
            self.game.stones, self.game.region_of_interest, self.cn.next_player
        )
        verify_role_context = (
            _ctx_own,
            _ctx_opp,
            solver_attacks,
            float((self.settings or {}).get("ko_success_ownership", TSUMEGO_SUCCESS_OWNERSHIP)),
        )
        ko_move = self._pick_ko_win_move(candidate_moves, min_visits, player_sign, solver_attacks)
        if ko_move is not None:
            return ko_move
        self._log_candidates(candidate_moves, stones, player_sign)
        selection_args = (
            candidate_moves,
            self.cn.ownership,
            stones,
            self.game.board_size,
            player_sign,
            max_points_behind,
            gain_epsilon,
            min_visits,
            min_visit_ratio,
            points_epsilon,
        )
        eligible = tsumego_eligible_candidates(candidate_moves, max_points_behind, min_visits)
        if len(eligible) <= 1:
            # 対抗馬が居ない＝この手番で戦略は何も判断していない（KataGo の最善手をそのまま返すだけ）。
            # gain・同深さ検証・救済・コウ経路検査・コウ脱出は全部「目数ガード内の候補を比べる」
            # 機構なので、eligible が1手に潰れると揃って不発になる。root が1手に visits を集中させ、
            # 残りが min_visits 未満に沈むと起きる（実測 case Q 2026-07-31: H13 が 1800visits 中 1764、
            # 12000visits でも 11943 を占め、正解 N9 は v1〜v4 で eligible から脱落。全盤 20000visits
            # でも N9 は v3・winrate 0.450 で、KataGo の value がこの準備手を読めていない）。
            # 「候補37手」だけを見ると選択則が37手から選んだように読めてしまい誤答の切り分けが
            # 遅れるので、不発だったことをログに残す
            self.game.katrain.log(
                f"[{self.strategy_name}] 対抗馬なし: 目数ガード＋min_visits={min_visits} を通ったのは "
                f"{[c['move'] for c in eligible] or '0手'}（候補{len(candidate_moves)}手中）。"
                f"gain・同深さ検証・救済・コウ経路検査は全て不発で、KataGo の最善手をそのまま返します",
                OUTPUT_INFO,
            )
        chosen = select_tsumego_move(*selection_args)
        if chosen is None:
            # ownership が無い（_enable_ownership が false 等）。無言で劣化させず既定動作に戻す
            self.game.katrain.log(
                f"[{self.strategy_name}] ownership が取得できないため最善手にフォールバックします"
                f"（engine/_enable_ownership を確認してください）",
                OUTPUT_INFO,
            )
            chosen = candidate_moves[0]
            gain_text = "ownership なし"
        else:
            escape_value, escape_label = None, "コウ脱出"
            score_best = tsumego_score_best(eligible)
            # 手番内投機: この後の段（救済・コウ経路検査）が撃つことになりそうな子局面を
            # 同一条件・低優先度で先回り発行して NN キャッシュを温める（結果は捨てる＝
            # 判定への影響ゼロ。実クエリの再クエリが 0.1〜0.3 秒で返る）。
            # 設計: docs/superpowers/specs/2026-08-03-tsumego-latency-overlap-design.md
            self._fire_speculation(
                tsumego_speculation_plan(
                    candidate_moves,
                    eligible,
                    chosen,
                    score_best,
                    self.cn.ownership,
                    stones,
                    self.game.board_size,
                    player_sign,
                    min_visits,
                    min_visit_ratio,
                    points_epsilon,
                    rescue_margin=float((self.settings or {}).get("gain_rescue_margin", TSUMEGO_GAIN_RESCUE_MARGIN)),
                    include_rescue=(self.settings or {}).get("gain_verify", True),
                    include_ko_screen=(self.settings or {}).get("tie_ko_screen", True),
                )
            )
            if (
                score_best is not None
                and chosen["move"] != score_best["move"]
                and tsumego_needs_score_best_verify(chosen, score_best, points_epsilon)
            ):
                # 挑戦者は選択手だけでなく gain 降順の contenders も渡す。gain 1位がノイズ手
                # だった run で2位以下の本物が機会を失い目数最善へ巻き戻る（実測 case W）＝
                # 救済側が case F2 で学んだのと同じ構図（`tsumego_score_best_challengers`）
                challengers = tsumego_score_best_challengers(
                    chosen,
                    eligible,
                    score_best,
                    self.cn.ownership,
                    stones,
                    self.game.board_size,
                    player_sign,
                    min_visit_ratio,
                )
                if len(challengers) > 1:
                    self.game.katrain.log(
                        f"[{self.strategy_name}] 同深さ検証: 挑戦者は gain 降順で "
                        + " ".join(c["move"] for c in challengers)
                        + f"（目数最善 {score_best['move']} が incumbent）",
                        OUTPUT_DEBUG,
                    )
                chosen = self._verified_choice(
                    score_best, challengers, stones, player_sign, fallback=chosen, role_context=verify_role_context
                )
            if (self.settings or {}).get("gain_verify", True):
                # 救済: gain 争いに参加できなかった候補（目数ガード外・深さゲート外）でも gain が
                # 明確に上回る手は同深さ検証にかける。検証なしでは絶対に採用しない（ガード外の
                # 大損な手や偽 gain の浅い手も含むため）。採用マージンも rescue_margin（厳格）。
                # 実測: case G2 は正解がガード帯を、case H は深さゲート（visit比0.49）を
                # わずかに外れてコイン投げで足切りされた。複数候補を検証に渡すのは case F2
                # 対策（ノイズ手が gain 1位に立ち、トップ1指名では本物が影に隠れて誤答した）
                rescue_margin = float((self.settings or {}).get("gain_rescue_margin", TSUMEGO_GAIN_RESCUE_MARGIN))
                rescues = tsumego_rescue_candidates(
                    candidate_moves,
                    tsumego_gain_contenders(eligible, score_best, min_visit_ratio),
                    chosen,
                    self.cn.ownership,
                    stones,
                    self.game.board_size,
                    player_sign,
                    min_visits,
                    rescue_margin,
                )
                if rescues:
                    # visit比も出す＝救済の床（`TSUMEGO_GAIN_RESCUE_MIN_VISIT_RATIO`）の両側を
                    # ログだけで測れるようにするため（実測で本物と偽の帯が近い）
                    top_visits = max((c.get("visits", 0) for c in candidate_moves), default=0) or 1
                    self.game.katrain.log(
                        f"[{self.strategy_name}] 救済: "
                        + " ".join(
                            f"{c['move']}(pt{c['pointsLost']:+.2f}/v{c.get('visits', 0)}"
                            f"/{c.get('visits', 0) / top_visits:.2f})"
                            for c in rescues
                        )
                        + f" の gain が選択手 {chosen['move']} を gain_rescue_margin={rescue_margin} 超えて"
                        f"上回るため同深さ検証にかけます",
                        OUTPUT_INFO,
                    )
                    chosen = self._verified_choice(
                        chosen,
                        rescues,
                        stones,
                        player_sign,
                        incumbent_label="選択手",
                        margin=rescue_margin,
                        fallback=chosen,
                        role_context=verify_role_context,
                    )
            if (self.settings or {}).get("tie_ko_screen", True):
                # クラスの裁定（詰碁の順序 無条件 > コウ）は選択パイプラインの最後に置く。
                # コウで殺す手の gain・目数・同深さ検証値は「コウに勝った」前提の実信号なので
                # （実測 case M: gain +1.9 単独首位・検証 +1.29 で追認）、バンド・検証・救済の
                # どの経路で選ばれてもスコア系メトリックではクラス混同を検出できない。
                # 選択手が clean なら検査1本で終わる。対抗馬の検査は選択手がコウ経路のときだけ
                pool = tsumego_class_screen_pool(chosen, eligible)
                class_screen_applies = tsumego_class_screen_applies(chosen, eligible)
                # 選択手だけ敏感側の比で検査する（見逃すとクラス裁定が丸ごと no-op になるため）。
                # 格下げ先候補（pool[1:]）は保守側のまま＝過検出は脱出の誤爆に化ける
                # 選択手だけ「打つ側の既存コウ」を除外して検査する（対抗馬側に掛けると改修起因の誤答＝定数のコメント）
                if class_screen_applies and self._ko_route_screen(
                    [chosen], ratio=TSUMEGO_KO_REPLY_RATIO_CHOSEN, want_ownership=True, ignore_mover_preexisting=True
                ):
                    ko_routes = frozenset({chosen["move"]}) | self._ko_route_screen(pool[1:])
                    declassed = tsumego_declass_choice(chosen, pool, ko_routes, points_epsilon)
                    # clean は「無条件に解いた」の証拠にならない（攻めないので何も起きない手も
                    # clean になる）。格下げ先が本当に解いているかを同深さの ownership で
                    # 確かめてから差し替える（`tsumego_declass_confirmed`。役割が読めれば役割石、
                    # 読めなければ自石・相手石の厳しいほう＝枠なしの case W）
                    if declassed["move"] != chosen["move"] and not self._declass_target_confirmed(
                        declassed, solver_attacks, player_sign
                    ):
                        declassed = chosen
                    if declassed["move"] != chosen["move"]:
                        self.game.katrain.log(
                            f"[{self.strategy_name}] コウ経路検査: 選択手 {chosen['move']} を格下げし、"
                            f"無条件の {declassed['move']} を採用します（詰碁の順序: 無条件 > コウ）",
                            OUTPUT_INFO,
                        )
                        chosen = declassed
                    elif tsumego_ko_escape_applies(pool, ko_routes, solver_attacks):
                        # 目数ガード内が全部コウ＝正解（無条件）は候補プールの外にいる、という信号。
                        # root policy の上位から探し直す（`_ko_escape_choice`）。
                        # clean な対抗馬が居ても役割が分かっていれば探す（`tsumego_ko_escape_applies`）
                        clean_rivals = [c for c in pool if c["move"] not in ko_routes]
                        self.game.katrain.log(
                            f"[{self.strategy_name}] コウ経路検査: 選択手 {chosen['move']} はコウ経路で、"
                            + (
                                "clean な対抗馬 "
                                + " ".join(f"{c['move']}(pt{c['pointsLost']:+.2f})" for c in clean_rivals)
                                + " には格下げしていない（目数同着バンドの外＝守り方のセキは目数で"
                                "必ず劣るので「答えがコウ」の根拠にはならない、または格下げ先が"
                                "詰碁を解いていない）"
                                if clean_rivals
                                else "clean な対抗馬が居ない"
                            )
                            + "ため、プールの外を探します",
                            OUTPUT_INFO,
                        )
                        # 脱出の採否は「その手で詰碁が成立しているか」の判定なので、gain と違って
                        # **成否を担っている石だけ**で測る。全リージョン石だと守り方のセキが
                        # 相手33子に支配されてコウ生きより低く出て、正解が却下される
                        # （実測 case T: 全石 J2 -16.66 > L1 -19.79 だが自石だけなら +0.99 < +1.00/子）。
                        # 役割不明なら従来どおり全石（case O の校正はこの経路）
                        own_stones, opponent_stones = tsumego_region_stones_by_player(
                            self.game.stones, self.game.region_of_interest, self.cn.next_player
                        )
                        # 除外するのはコウ経路と分かった手だけ。pool に残った clean な対抗馬は
                        # 「役割が分かっているから脱出する」経路で初めて出てくる候補なので、
                        # policy 上位と同じ土俵（同深さ・役割ごとの石）で測って比べる。
                        # 全員コウの経路（case O）では ko_routes ⊇ pool なので従来と同じ集合になる
                        chosen, escape_value = self._ko_escape_choice(
                            chosen,
                            candidate_moves,
                            {c["move"] for c in pool if c["move"] in ko_routes},
                            tsumego_role_stones(own_stones, opponent_stones, solver_attacks),
                            player_sign,
                        )
                    else:
                        # clean な対抗馬は居るが同着バンドの外で、**役割も読めない**＝答えがコウの
                        # 詰碁とみなす（case R）。脱出も前提が偽なので走らせない
                        # （`tsumego_ko_escape_applies` 参照）
                        self.game.katrain.log(
                            f"[{self.strategy_name}] コウ経路検査: 選択手 {chosen['move']} はコウ経路だが、"
                            f"clean な対抗馬 "
                            + " ".join(
                                f"{c['move']}(pt{c['pointsLost']:+.2f})"
                                for c in pool
                                if c["move"] not in ko_routes
                            )
                            + f" は目数同着バンド（points_epsilon={points_epsilon}）の外なので格下げしません"
                            f"（役割が読めないので「答えがコウの詰碁」とみなす）",
                            OUTPUT_INFO,
                        )
                elif class_screen_applies:
                    # 選択手は clean。詰碁の順序で最下位なのは「相手が無条件で生きる／自石が死ぬ」＝
                    # 失敗なので、成立していない clean を採るくらいならコウ経路のほうが上位になる
                    # （格下げの裏返し＝`_ko_promotion_choice`。実測 case V2）
                    chosen, promoted_value = self._ko_promotion_choice(
                        chosen,
                        candidate_moves,
                        solver_attacks,
                        player_sign,
                        dominant=not tsumego_decision_is_ambiguous(candidate_moves),
                    )
                    if promoted_value is not None:
                        escape_value, escape_label = promoted_value, "クラス格上げ"
            if escape_value is not None:
                # 脱出で採った手の root ownership は 1visit の生評価なので gain を出しても意味がない
                # （実測 case O: 正解 A11 の root gain は -16.99）。同深さ検証値のほうを見せる
                gain_text = f"{escape_label}/同深さ検証{escape_value:+.2f}"
            else:
                gain = tsumego_ownership_gain(
                    self.cn.ownership, chosen["ownership"], stones, self.game.board_size, player_sign
                )
                gain_text = f"gain={gain:+.2f}"
        move = Move.from_gtp(chosen["move"], player=self.cn.next_player)
        self.game.katrain.log(
            f"[{self.strategy_name}] Final decision: {move.gtp()} "
            f"({gain_text}, pointsLost={chosen['pointsLost']:+.2f}, "
            f"visits={chosen.get('visits', 0)}, "
            f"候補{len(candidate_moves)}手（うち対抗馬{len(eligible)}手）, gain集計石{len(stones)}子, "
            f"max_points_behind={max_points_behind}, "
            f"gain_epsilon={gain_epsilon}, min_visits={min_visits}, "
            f"gain_min_visit_ratio={min_visit_ratio}, points_epsilon={points_epsilon})",
            OUTPUT_DEBUG,
        )
        return move, f"詰碁戦略: {len(candidate_moves)}手から {move.gtp()} を選択（{gain_text}）"

    def _fire_speculation(self, plan):
        """温めプランを低優先度で発行する。結果は捨てる＝着手判定への影響は構造的にゼロ。

        投機クエリは使い捨て複製ゲームの子ノードに紐づける（`_region_prefetch_sim` と同じ
        パターン）＝ terminate が投機だけに当たり、本譜ノードのクエリを巻き込まない。
        条件（visits・ownership・untilDepth・wRN・リージョン）は実クエリと完全一致させる
        — KataGo の NN キャッシュは ownerMap の有無や設定差を区別するため、ずれた温めは
        1秒も速くしない（実測 2026-08-01 prefetch_cache_probe.py）。

        投機は純最適化＝どの失敗も着手生成に伝播させない（結果は元々捨てるだけなので、
        ここで起きる例外はすべて黙って諦めてよい）。
        """
        if not plan:
            return
        sim = tsumego_simulation_game(self.game, self.cn)
        if sim is None:
            return
        base = sim.current_node
        try:
            engine = self.game.engines[self.cn.next_player]
        except Exception as exc:
            self.game.katrain.log(
                f"[{self.strategy_name}] 投機温め: engine 取得に失敗（投機を中止）: {exc}",
                OUTPUT_DEBUG,
            )
            return
        visits = int((self.settings or {}).get("gain_verify_visits", TSUMEGO_GAIN_VERIFY_VISITS))
        fired = []
        for item in plan:
            try:
                sim.set_current_node(base)
                child = sim.play(Move.from_gtp(item["move"], player=self.cn.next_player))
                wrn = item["wide_root_noise"]
                engine.request_analysis(
                    child,
                    callback=lambda _analysis, _partial: None,
                    error_callback=lambda _error: None,
                    visits=visits,
                    time_limit=False,
                    ownership=True,
                    region_of_interest=self.game.region_of_interest,
                    region_until_depth=item["until_depth"],
                    extra_settings=region_analysis_extra_settings(
                        visits,
                        getattr(self.game, "region_analysis_wide_root_noise", REGION_ANALYSIS_WIDE_ROOT_NOISE)
                        if wrn is None
                        else wrn,
                    ),
                    priority=PRIORITY_TSUMEGO_SPECULATION,
                )
                self._speculative_nodes.append(child)
                fired.append(item["move"])
            except IllegalMoveException:
                continue
            except Exception as exc:
                self.game.katrain.log(
                    f"[{self.strategy_name}] 投機温め: {item.get('move')} の発行に失敗（無視して続行）: {exc}",
                    OUTPUT_DEBUG,
                )
                continue
        if fired:
            self.game.katrain.log(
                f"[{self.strategy_name}] 投機温め: {fired} の子局面を先回り発行（{visits}visits・結果は捨てる）",
                OUTPUT_DEBUG,
            )

    def _cancel_speculation(self):
        """未消化の投機クエリを打ち切る（結果はもともと捨てるだけなので副作用なし）"""
        nodes = self._speculative_nodes
        self._speculative_nodes = []
        for node in nodes:
            for engine in set(self.game.engines.values()):
                engine.terminate_queries(only_for_node=node)

    def _log_candidates(self, candidate_moves, stones, player_sign, top=5):
        """上位候補を visits / 最多手比 / 目数 / gain つきで残す。

        誤答の切り分けをログだけで済ませるため（case F の調査では、ログに選択手の gain しか
        無かったので盤面を再構築するまで「gain ノイズか本物の信号か」が分からなかった）。
        """
        root_ownership = self.cn.ownership
        if not root_ownership:
            return
        rows = [
            (
                c["move"],
                c.get("visits", 0),
                c["pointsLost"],
                tsumego_ownership_gain(root_ownership, c["ownership"], stones, self.game.board_size, player_sign),
            )
            for c in candidate_moves
            if c.get("ownership")
        ]
        if not rows:
            return
        ref = max(row[1] for row in rows) or 1
        text = lambda row: f"{row[0]}(v{row[1]}/{row[1] / ref:.2f} pt{row[2]:+.2f} g{row[3]:+.2f})"  # noqa: E731
        self.game.katrain.log(
            f"[{self.strategy_name}] gain順: " + " ".join(text(r) for r in sorted(rows, key=lambda r: -r[3])[:top]),
            OUTPUT_DEBUG,
        )
        self.game.katrain.log(
            f"[{self.strategy_name}] 目数順: " + " ".join(text(r) for r in sorted(rows, key=lambda r: r[2])[:top]),
            OUTPUT_DEBUG,
        )

    def _ko_route_screen(self, pool, ratio=TSUMEGO_KO_REPLY_RATIO, want_ownership=False, ignore_mover_preexisting=False):
        """pool の各候補を1手進めてリージョン解析し、コウ経路の候補の手（GTP）を返す。

        詰碁の正解順序は 無条件 > コウ で、目数はクラス内のタイブレークにすぎない。
        コウでも勝てると KataGo が読み切った局面では、コウで殺す手のスコア系メトリック
        （gain・目数・同深さ検証値）は全て「コウに勝った」前提の値になりクラスが見えない
        （実測 case K: A12/C13 が 4/4 観測で 0.1 目差以内。case M: gain +1.9 が実信号で
        単独首位、同深さ検証 +1.29 もコウ側を追認）。クラス差は「守り方に局所応答を
        強制する」リージョン子局面解析の最善応手 PV にだけ現れる（実測 case K 3/3 /
        case M 2/2 run 安定: M2 には白 K1 → 黒 M4 の1子取りコウ形、K1/C13 は clean）。
        検出は `tsumego_pv_reaches_region_ko`。

        子局面の解析は **PV の内容そのものが証拠**なので、歩く深さぶんリージョン外を禁じて
        撃つ（`TSUMEGO_KO_REGION_UNTIL_DEPTH`）。既定の untilDepth=1 では ply2 以降の PV が
        枠へ手抜きしてコウが現れない（実測 case P: 検出 1/4 → 4/4）。同じ理由で
        **wideRootNoise も切る**（`TSUMEGO_KO_SCREEN_WIDE_ROOT_NOISE`）— 応手の並び自体が証拠
        なのに、root ノイズが run ごとに visits の配り方を変えて比を揺らす（実測 case M:
        wRN=0.04 で比 0.44〜0.88 とばらつき本番 3/6 で検出漏れ → wRN=0 で 0.15 が 4/4 不動）。

        `ratio` は「守り方が選べる競争力のある抵抗」の下限比。選択手には敏感側
        （`TSUMEGO_KO_REPLY_RATIO_CHOSEN`）、格下げ先候補には保守側(既定)を渡す
        ＝検出漏れと過検出のコストが非対称だから（定数のコメント参照）。

        コストは候補1つあたり解析1本（gain_verify_visits）。呼び出し側は選択手を先に
        検査し、コウ経路だったときだけ対抗馬を検査する（通常の手番は1本で済む）。
        候補が複数のときは解析を並列に発行する（内容・判定順は1本ずつと同一）。

        `want_ownership` は選択手の検査用: ownership 付きで撃って生解析を memo し、同条件の
        `_region_child_verdict`（クラス格上げの incumbent 検証）が同じ子局面を撃ち直さずに済む
        ようにする。includeOwnership は探索に影響しない（探索木からの集計のみ）。
        """
        settings = self.settings or {}
        visits = int(settings.get("gain_verify_visits", TSUMEGO_GAIN_VERIFY_VISITS))
        player = self.cn.next_player
        region = self.game.region_of_interest
        routes = set()
        pending = []
        for cand in sorted(pool, key=lambda c: -c.get("visits", 0))[:TSUMEGO_TIE_KO_MAX_CANDIDATES]:
            # 候補自身がコウを開始する形（実測 case L: L5 の1子取り）は解析クエリ不要で確定
            if tsumego_candidate_reaches_region_ko(
                self.game, self.cn, cand["move"], [], region, ignore_mover_preexisting=ignore_mover_preexisting
            ):
                routes.add(cand["move"])
                self.game.katrain.log(
                    f"[{self.strategy_name}] コウ経路検査: {cand['move']} はコウ経路"
                    f"（候補自身がリージョン内のコウ形の1子取り）",
                    OUTPUT_INFO,
                )
                continue
            sim = tsumego_simulation_game(self.game, self.cn)
            if sim is None:
                self.game.katrain.log(f"[{self.strategy_name}] コウ経路検査: 局面を再現できないため省略", OUTPUT_DEBUG)
                break
            try:
                node = sim.play(Move.from_gtp(cand["move"], player=player))
            except IllegalMoveException:
                continue
            pending.append(
                (
                    cand,
                    self._start_region_root(
                        node,
                        visits,
                        ownership=want_ownership,
                        until_depth=TSUMEGO_KO_REGION_UNTIL_DEPTH,
                        wide_root_noise=TSUMEGO_KO_SCREEN_WIDE_ROOT_NOISE,
                    ),
                )
            )
        self._wait_region_roots([handle for _, handle in pending])
        for cand, handle in pending:
            root = handle.get("root")
            if want_ownership and root is not None and root.get("ownership") is not None:
                memo = getattr(self, "_screen_root_memo", None)
                if memo is not None:
                    memo[cand["move"]] = {
                        "visits": visits,
                        "wide_root_noise": TSUMEGO_KO_SCREEN_WIDE_ROOT_NOISE,
                        "until_depth": TSUMEGO_KO_REGION_UNTIL_DEPTH,
                        "root": root,
                    }
            replies = (root or {}).get("moves") or []
            # 拮抗している応手は全部歩く。top 1本では応手ランキングの分散でコウを見逃す
            # （実測 case M: 白のコウ仕掛け K1 と穏健な M4 が拮抗し、M4 が top の run で素通り）
            walk = tsumego_competitive_replies(replies, ratio)
            if not walk:
                continue
            ko_reply = next(
                (
                    r
                    for r in walk
                    if tsumego_candidate_reaches_region_ko(
                        self.game,
                        self.cn,
                        cand["move"],
                        r.get("pv") or [],
                        region,
                        ignore_mover_preexisting=ignore_mover_preexisting,
                    )
                ),
                None,
            )
            if ko_reply is not None:
                routes.add(cand["move"])
                self.game.katrain.log(
                    f"[{self.strategy_name}] コウ経路検査: {cand['move']} はコウ経路"
                    f"（応手 {ko_reply.get('move')} の PV がリージョン内のコウ形に到達）",
                    OUTPUT_INFO,
                )
            else:
                self.game.katrain.log(
                    f"[{self.strategy_name}] コウ経路検査: {cand['move']} は無条件"
                    f"（候補自身・拮抗応手 {[r.get('move') for r in walk]} の PV ともコウ形なし）",
                    OUTPUT_DEBUG,
                )
        return frozenset(routes)

    def _declass_target_confirmed(self, target, solver_attacks, player_sign):
        """格下げ先が本当に詰碁を解いているかを同深さで測る（解析1本）。

        判定の中身と実測は `tsumego_declass_confirmed` の docstring を参照。格下げが起きようと
        している手番でしか走らないので、通常の手番のコストは増えない。

        **役割が読めない枠なし盤でも走らせる**（旧実装はここで即 True を返していた＝case W）。
        尺度は成功判定と同じ `tsumego_success_ownership` で、役割が読めれば役割石だけ・読めなければ
        自石と相手石の1子平均の小さいほう。どちらも**同じ子局面解析1本**から取る。
        """
        settings = self.settings or {}
        visits = int(settings.get("gain_verify_visits", TSUMEGO_GAIN_VERIFY_VISITS))
        threshold = float(settings.get("ko_success_ownership", TSUMEGO_SUCCESS_OWNERSHIP))
        own_stones, opponent_stones = tsumego_region_stones_by_player(
            self.game.stones, self.game.region_of_interest, self.cn.next_player
        )
        role_stones = tsumego_role_stones(own_stones, opponent_stones, solver_attacks)
        verdict = self._region_child_verdict(target["move"], role_stones, player_sign, visits)
        per_stone = (
            None
            if verdict is None
            else tsumego_success_ownership(
                verdict["ownership"],
                own_stones,
                opponent_stones,
                self.game.board_size,
                player_sign,
                solver_attacks,
            )
        )
        confirmed = tsumego_declass_confirmed(per_stone, threshold)
        if per_stone is None:
            self.game.katrain.log(
                f"[{self.strategy_name}] コウ経路検査: 格下げ先 {target['move']} の成否を測れないため"
                f"従来どおり格下げします",
                OUTPUT_INFO,
            )
        else:
            scope = (
                f"役割石{len(role_stones)}子"
                if solver_attacks is not None
                else f"自石{len(own_stones)}子・相手石{len(opponent_stones)}子の厳しいほう"
            )
            self.game.katrain.log(
                f"[{self.strategy_name}] コウ経路検査: 格下げ先 {target['move']} の同深さ{visits}visits・"
                f"{scope}は{per_stone:+.2f}/子"
                + (
                    f"（>= ko_success_ownership={threshold}）＝無条件で成立"
                    if confirmed
                    else f"（< ko_success_ownership={threshold}）＝詰碁を解いていないので格下げしません"
                ),
                OUTPUT_INFO,
            )
        return confirmed

    def _region_child_verdict(self, move_gtp, stones, player_sign, visits, wide_root_noise=None):
        """候補手を1手進め、リージョン解析**1本**で「コウ経路か」と「同深さ ownership」を同時に取る。

        コウ経路の判定は `_ko_route_screen` と同じ手順（候補手自身の1子取り＋守り方の拮抗応手の
        PV）。あちらは ownership を要求しないので、脱出の判定に必要な絶対 ownership を得るために
        こちらを別に用意する（選択手だけは両方で1本ずつ撃つことになるが、脱出はコウ一色のときに
        しか走らないので実害はない。既に回帰の取れている `_ko_route_screen` を触らずに済むほうを取る）。

        リージョンの拘束深さは**コウ検出より深い** `TSUMEGO_VERDICT_UNTIL_DEPTH`。ここは
        「その手で相手が死ぬか」を聞く判定なので、拘束が局所の攻防より先に切れると守り方が枠外へ
        逃げ、その群を捨てた局面が評価されて**失敗手が「相手は死んだ」と読まれる**（実測 case Y）。
        `value` は候補と incumbent を同条件で測った相対比較にしか使わないので、拘束を深くしても
        両者に同じだけ効く。

        `wide_root_noise` の既定（None）は本譜と同じ設定＝**脱出の校正（case O/T/F）はこの条件**。
        **`ko` フラグそのものを裁定に使う呼び出しだけ** `TSUMEGO_KO_SCREEN_WIDE_ROOT_NOISE`(0) を
        渡す（root の Dirichlet ノイズが応手の visits 比を run ごとに揺らす＝case M。格上げ
        `_ko_promotion_choice` はクラスで決めるのでこちら側）。

        選択手のコウ経路検査（`_ko_route_screen` want_ownership=True）が同条件で撃った生解析が
        memo に残っていればそれを使う＝同じ子局面を同じ設定で撃ち直さない（サンプルを共有する
        だけで判定ロジックは同一）。**拘束深さも一致を要求する**（あちらは 6、こちらは 12 なので
        現状は一致しない＝共有しない。深さの違う解析を混ぜると case Y の誤答がそのまま戻る）。

        取れなければ None。
        """
        memo = (getattr(self, "_screen_root_memo", None) or {}).get(move_gtp)
        if (
            memo is not None
            and memo["visits"] == visits
            and memo["wide_root_noise"] == wide_root_noise
            and memo["until_depth"] == TSUMEGO_VERDICT_UNTIL_DEPTH
        ):
            return self._child_verdict_from_root(move_gtp, memo["root"], stones, player_sign)
        player = self.cn.next_player
        sim = tsumego_simulation_game(self.game, self.cn)
        if sim is None:
            return None
        try:
            node = sim.play(Move.from_gtp(move_gtp, player=player))
        except IllegalMoveException:
            return None
        root = self._analyze_region_root(
            node,
            visits,
            ownership=True,
            until_depth=TSUMEGO_VERDICT_UNTIL_DEPTH,
            wide_root_noise=wide_root_noise,
        )
        if root is None or root.get("ownership") is None:
            return None
        return self._child_verdict_from_root(move_gtp, root, stones, player_sign)

    def _child_verdict_from_root(self, move_gtp, root, stones, player_sign):
        """子局面の生解析から {ko, ko_reply, value, lead, ownership} を組む（`_region_child_verdict` の判定部）

        `ownership` は生の盤グリッドをそのまま返す。`value` は呼び出し側が渡した1グループぶんの
        合計しか持たないので、**同じ解析から別の石グループも測りたい**呼び出し（役割が読めない
        ときの格下げ確認＝自石と相手石の両方を見る `_declass_target_confirmed`）が
        子局面をもう1本撃たずに済むようにするため。
        """
        region = self.game.region_of_interest
        ko_reply = None
        if tsumego_candidate_reaches_region_ko(self.game, self.cn, move_gtp, [], region):
            ko_reply = "候補手自身"
        else:
            walk = tsumego_competitive_replies(root.get("moves") or [])
            hit = next(
                (
                    r
                    for r in walk
                    if tsumego_candidate_reaches_region_ko(self.game, self.cn, move_gtp, r.get("pv") or [], region)
                ),
                None,
            )
            if hit is not None:
                ko_reply = hit.get("move")
        return {
            "ko": ko_reply is not None,
            "ko_reply": ko_reply,
            "value": tsumego_absolute_ownership(root["ownership"], stones, self.game.board_size, player_sign),
            "lead": player_sign * root["lead"],
            "ownership": root["ownership"],
        }

    def _child_verdicts(self, moves, stones, player_sign, visits, wide_root_noise=None):
        """複数候補の `_region_child_verdict` を並列解析でまとめて取る。{move: verdict} を返す。

        sim の構築と PV 歩きは従来どおり直列・従来順で、解析クエリの発行→待ちだけを束ねる
        （クエリ内容・判定は1本ずつ撃つのと同一。取れなかった手は dict に入らない＝None 相当）。
        """
        pending = {}
        for move_gtp in moves:
            if move_gtp in pending:
                continue
            memo = (getattr(self, "_screen_root_memo", None) or {}).get(move_gtp)
            if (
                memo is not None
                and memo["visits"] == visits
                and memo["wide_root_noise"] == wide_root_noise
                and memo["until_depth"] == TSUMEGO_VERDICT_UNTIL_DEPTH
            ):
                pending[move_gtp] = {"root": memo["root"]}
                continue
            sim = tsumego_simulation_game(self.game, self.cn)
            if sim is None:
                continue
            try:
                node = sim.play(Move.from_gtp(move_gtp, player=self.cn.next_player))
            except IllegalMoveException:
                continue
            pending[move_gtp] = self._start_region_root(
                node,
                visits,
                ownership=True,
                until_depth=TSUMEGO_VERDICT_UNTIL_DEPTH,
                wide_root_noise=wide_root_noise,
            )
        self._wait_region_roots([h for h in pending.values() if "_visits" in h])
        verdicts = {}
        for move_gtp, handle in pending.items():
            root = handle.get("root")
            if root is None or root.get("ownership") is None:
                continue
            verdicts[move_gtp] = self._child_verdict_from_root(move_gtp, root, stones, player_sign)
        return verdicts

    def _ko_promotion_choice(self, chosen, candidate_moves, solver_attacks, player_sign, dominant=False):
        """clean な選択手が詰碁を成立させていないとき、上位クラス（無条件 > コウ）へ格上げする。

        クラス裁定はこれまで**格下げ方向（コウ → 無条件）しか持っていなかった**。ところが
        詰碁の順序で最下位なのは「相手が無条件で生きる／自石が無条件で死ぬ」＝**失敗**であって、
        成立していない clean 手はコウ手より下にいる。格下げ側だけだと、選択手が clean で失敗して
        いる局面で機構が丸ごと沈黙する。

        実測 case V2（2026-07-31、case V の続き＝黒L12 白N10 まで進めた局面・黒は攻め方。
        正解 N13 でコウ、AI は K10 を打って白の無条件生き）:

            K10（選択・clean） pt+0.42 v1069 prior1位   相手石 -0.91/-1.00 /子
            L11（対抗馬・clean）pt+0.41 v676  prior2位   相手石 -0.99/-0.99 /子
            N13（正解・**コウ**）pt+7.97 v17  prior3位   相手石 -1.00/-1.00 /子
            L13（clean）        pt+7.71 v2   prior4位   相手石 -1.00/-1.00 /子

        ＝**どの手でも白は生きる**と読まれており、目数・gain・同深さ ownership のどれも正解を
        指さない（正解は目数ガード best+2.0 の外で v17、gain も同着）。分離できるのはクラスだけで、
        N13 だけが「応手 L11 の PV がリージョン内のコウ形に到達」と 2/2 run で出る。

        探す先が root policy なのは case O と同じ理由（value が壊れた手に visits は付かない）。
        実測の prior は K10 .196 / L11 .0172 / **N13 .0133** / L13 .0021 で、残り全部が NN 下限
        .00009＝正解は `ko_escape_min_prior`(0.001) の上、下限手との間に 20 倍の崖がある。

        **トリガーは絶対判定（役割石の1子平均 < `ko_success_ownership`）で、相対比較ではない**。
        枠あり8ケースの実測では、正解の clean 手は例外なく ply1・800visits で成立している
        （D A4 +0.99 / E K1 +1.00 / J N10 +1.00 / K C13 +0.99 / L J6 +0.99 / M K1 +0.98（守り方）/
        P J1 +0.99 / T M1 +1.00（守り方））ので、この機構はそれらの手番では**1本も解析せずに
        素通りする**（root の movesOwnership で先に振るう）。

        役割が読めない（枠なし）盤では走らない＝成否を測る尺度が無く、全リージョン石の合計では
        成否が分離できないため（case R）。

        `dominant`（KataGo が visits・目数の両方で1手に確信している手番）のときは、格上げ先が
        **その手で実際に詰碁が成立している**ことを要求する（採用ループのコメント参照）。この帯では
        格上げは実測で 6/6（リプレイ）・3/3（実GUI）すべて誤答だった。case V2 は ambiguous 帯なので
        影響を受けない。

        (採用する候補, 検証値) を返す。格上げしなければ (chosen, None)。
        """
        settings = self.settings or {}
        max_candidates = int(settings.get("ko_escape_candidates", TSUMEGO_KO_ESCAPE_MAX_CANDIDATES))
        if solver_attacks is None or max_candidates <= 0:
            return chosen, None
        threshold = float(settings.get("ko_success_ownership", TSUMEGO_SUCCESS_OWNERSHIP))
        visits = int(settings.get("gain_verify_visits", TSUMEGO_GAIN_VERIFY_VISITS))
        min_prior = float(settings.get("ko_escape_min_prior", TSUMEGO_KO_ESCAPE_MIN_PRIOR))
        own_stones, opponent_stones = tsumego_region_stones_by_player(
            self.game.stones, self.game.region_of_interest, self.cn.next_player
        )
        role_stones = tsumego_role_stones(own_stones, opponent_stones, solver_attacks)
        if not role_stones:
            return chosen, None
        # 解析を撃つ前に root の movesOwnership で振るう。成立していると読めているならクラス裁定は
        # 不要で、通常の手番のコストは 0 本のまま（実測の正解手は +0.98〜+1.00 でここを通らない）。
        # **省略のバーは threshold(0.5) ではなく確認レベル**（`TSUMEGO_PROMOTION_ROOT_CONFIRM`）:
        # movesOwnership は軽量な副産物で閾値近傍（+0.37〜+0.5）が run ごとに flip する。
        # 閾値近傍の「成立」で省略すると、子局面 verdict なら毎回正しく測れる手番
        # （実測 4d3f678f77: D5 +0.11〜+0.21 vs 正解 B5 +0.95〜+0.98）が run 依存で素通りする。
        # 0.5〜0.9 の帯は下の incumbent 子局面 verdict（wRN=0・ud12）が成立していれば従来どおり
        # 省略するので、増えるのは閾値近傍の手番の解析1本だけ＝採用規則は不変
        confirm_band = False  # 確認帯（threshold〜confirm）から入った格上げか
        if chosen.get("ownership"):
            root_per_stone = (
                tsumego_absolute_ownership(chosen["ownership"], role_stones, self.game.board_size, player_sign)
                / len(role_stones)
            )
            if root_per_stone >= TSUMEGO_PROMOTION_ROOT_CONFIRM:
                return chosen, None
            # 確認帯で開けた格上げは「決定的に成立する対抗馬」への差し替えに限る（下の
            # require_success）。root は「たぶん成立」と言っているので、成立を測れない
            # コウ経路（二値の検出だけ）への差し替えまで許すと、正解が ply1 不成立の
            # clean 手である問題で「たまたま省略」が「誤った格上げ」に化ける
            # （実測 2026-08-15 フルスイープ A/B 4e7d6932f4: 正解 D10〈−0.97/子＝ply1 で
            # 成否が出ない〉をコウ経路 B9〈−0.95/子〉へ差し替えて誤答。回復側の
            # 4d3f678f77 の B5 は +0.95〜+0.98＝成立なのでこの締めの影響を受けない）
            confirm_band = root_per_stone >= threshold
        incumbent = self._region_child_verdict(
            chosen["move"],
            role_stones,
            player_sign,
            visits,
            wide_root_noise=TSUMEGO_KO_SCREEN_WIDE_ROOT_NOISE,
        )
        if incumbent is None:
            return chosen, None
        if tsumego_ko_escape_succeeds(incumbent["value"], len(role_stones), threshold):
            self.game.katrain.log(
                f"[{self.strategy_name}] クラス格上げ: 選択手 {chosen['move']} は同深さ{visits}visits・"
                f"役割石{len(role_stones)}子で{incumbent['value'] / len(role_stones):+.2f}/子＝成立しているため不要",
                OUTPUT_DEBUG,
            )
            return chosen, None
        shortlist = tsumego_ko_escape_candidates(candidate_moves, {chosen["move"]}, min_prior, max_candidates)
        # prior 上位だけだと「root が実際に読んだ（visits が付いている）のに prior が低い」正解手を
        # 測り落とす（実測 2026-08-13 回答帳リプレイ 15fafed5: 正解 C2 は visits 2位 v282 なのに
        # prior 6位で shortlist 外＝probe 4手が全部不成立で誤答）。case O（正解が v1＝prior しか
        # 信号が無い）の探索先はそのままに、visits 上位を**和集合**で足す。採否は従来どおり
        # 1手ずつの成立検証（役割石の絶対判定）なので、増えるのは probe の本数だけ
        promo_seen = {c["move"] for c in shortlist} | {chosen["move"]}
        visits_extras = sorted(
            [
                c
                for c in candidate_moves
                if c.get("move")
                and c["move"] != "pass"
                and c["move"] not in promo_seen
                and c.get("prior", 0.0) >= min_prior
                and c.get("visits", 0) >= 10  # root が実際に読んだ手だけ（min_visits の既定と同じ床）
            ],
            key=lambda c: -(c.get("visits") or 0),
        )[:max_candidates]
        shortlist = shortlist + visits_extras
        if not shortlist:
            return chosen, None
        listed = " ".join("{}(p{:.4f})".format(c["move"], c.get("prior", 0.0)) for c in shortlist)
        self.game.katrain.log(
            f"[{self.strategy_name}] クラス格上げ: 選択手 {chosen['move']} は無条件だが"
            f"{incumbent['value'] / len(role_stones):+.2f}/子＝詰碁が成立していない（最下位クラス）ため、"
            f"policy 上位 {listed} を同深さ{visits}visits で測ります"
            f"（成否は役割石{len(role_stones)}子の1子平均 >= {threshold}）",
            OUTPUT_INFO,
        )
        # 独立な子局面なので全員分を並列で測る（評価順・採用規則・打ち切りログは従来どおり）
        verdicts = self._child_verdicts(
            [c["move"] for c in shortlist],
            role_stones,
            player_sign,
            visits,
            wide_root_noise=TSUMEGO_KO_SCREEN_WIDE_ROOT_NOISE,
        )
        # KataGo が1手に確信している手番では、成立していない手への格上げを採らない。
        # `tsumego_result_class` はコウ経路を `succeeds` と無関係に KO クラスへ置くので（それ自体は
        # 正しい＝コウ手の ownership は「コウに勝った前提」で高く出るため成立の読みでクラスを
        # 繰り上げてはいけない）、**incumbent も shortlist も全員が閾値未満**の局面では ownership が
        # 「どの手が解くか」を一切表現しておらず、順位を決めているのはコウ検出の二値だけになる。
        # 実測 2026-08-10（回答帳420手順 + 実GUIログ59本）: dominant 帯の格上げ採用は
        # **リプレイ 6/6・実GUI 3/3 が全部この状態（採用手が -1.00〜+0.17/子）で全部誤答**、
        # 一方 正答した2件は採用手が +0.94/+0.99＝成立していた。校正ケース case V2 は
        # v2/v1=0.63・pl_gap=0.01 で **ambiguous 帯**なのでこのゲートは構造的に掛からない。
        require_success = (
            dominant and bool(settings.get("promotion_dominant_requires_success", True))
        ) or confirm_band
        best = None
        for cand in shortlist:
            verdict = verdicts.get(cand["move"])
            if verdict is None:
                continue
            per_stone = verdict["value"] / len(role_stones)
            succeeds = tsumego_ko_escape_succeeds(verdict["value"], len(role_stones), threshold)
            result_class = tsumego_result_class(verdict["ko"], succeeds)
            label = {
                TSUMEGO_CLASS_UNCONDITIONAL: "無条件で成立",
                TSUMEGO_CLASS_KO: f"コウ経路（{verdict['ko_reply']}）",
                TSUMEGO_CLASS_FAILED: "成立していない（選択手と同じ最下位クラス）",
            }[result_class]
            if require_success and not succeeds:
                reason = "visits が1手に集中している" if dominant else "root は選択手を閾値近傍の成立と読んでいる"
                label += f"／{reason}ため、成立していない手へは格上げしません"
            self.game.katrain.log(
                f"[{self.strategy_name}] クラス格上げ: {cand['move']} 検証値{verdict['value']:+.2f}"
                f"（{per_stone:+.2f}/子） 目数{verdict['lead']:+.2f} → {label}",
                OUTPUT_INFO,
            )
            if require_success and not succeeds:
                continue
            if result_class < TSUMEGO_CLASS_FAILED and (best is None or result_class < best[0]):
                best = (result_class, cand, verdict)
            if best is not None and best[0] == TSUMEGO_CLASS_UNCONDITIONAL:
                break  # 無条件はクラスの最上位なので、これ以上測る必要が無い
        if best is None:
            self.game.katrain.log(
                f"[{self.strategy_name}] クラス格上げ: 上位クラスの手が無いため選択手 {chosen['move']} を維持します",
                OUTPUT_INFO,
            )
            return chosen, None
        promoted = "無条件" if best[0] == TSUMEGO_CLASS_UNCONDITIONAL else "コウ"
        self.game.katrain.log(
            f"[{self.strategy_name}] クラス格上げ: 成立していない {chosen['move']} より上位の "
            f"{promoted}の {best[1]['move']} を採用します"
            f"（詰碁の順序: 無条件 > コウ > 相手が無条件で生きる/自石が死ぬ）",
            OUTPUT_INFO,
        )
        return best[1], best[2]["value"]

    def _ko_escape_choice(self, chosen, candidate_moves, screened_moves, stones, player_sign):
        """選択手も対抗馬も全部コウ経路のとき、root が読まなかった policy 上位手から無条件手を探す。

        「目数ガード内が全部コウ」は、詰碁の順序（無条件 > コウ）からすると
        **正解が候補プールの外にいる**という信号になる。実測 case O（2026-07-31）では正解 A11 が
        root 12000visits でも 1visit のままで、その 1visit の評価（+28.74目損）で選択則の全ゲートから
        締め出されていた（詳細は `TSUMEGO_KO_ESCAPE_MAX_CANDIDATES` のコメント）。

        採用は「clean かつ、**その手で詰碁が成立していて**（`tsumego_ko_escape_succeeds`）、
        同深さ ownership がコウの選択手に tolerance 超えて劣らない」ときだけ。スコアで上回る
        ことは要求しない（コウ手のほうが高く出るのが正常）。答えが本当にコウの詰碁では clean な
        候補が成立判定を通らないので、この機構は何もしない。

        **成立判定を相対比較（tolerance）で代用してはいけない** — incumbent 自身が失敗して
        いると全候補が横並びになって退化する（実測 case F: 全員 −0.97〜−0.99/子 なのに
        0.08 差で1手が「最良」に選ばれ、選択手が捨てられた）。

        (採用する候補, 検証値) を返す。脱出しなかったときは (chosen, None)。
        """
        settings = self.settings or {}
        max_candidates = int(settings.get("ko_escape_candidates", TSUMEGO_KO_ESCAPE_MAX_CANDIDATES))
        if max_candidates <= 0:
            return chosen, None
        min_prior = float(settings.get("ko_escape_min_prior", TSUMEGO_KO_ESCAPE_MIN_PRIOR))
        tolerance = float(settings.get("ko_escape_tolerance", TSUMEGO_KO_ESCAPE_TOLERANCE))
        success_ownership = float(settings.get("ko_success_ownership", TSUMEGO_SUCCESS_OWNERSHIP))
        visits = int(settings.get("gain_verify_visits", TSUMEGO_GAIN_VERIFY_VISITS))
        shortlist = tsumego_ko_escape_candidates(candidate_moves, screened_moves, min_prior, max_candidates)
        if not shortlist:
            self.game.katrain.log(
                f"[{self.strategy_name}] コウ脱出: prior>={min_prior} の未検査候補が無いため打ち切ります",
                OUTPUT_INFO,
            )
            return chosen, None
        incumbent = self._region_child_verdict(chosen["move"], stones, player_sign, visits)
        if incumbent is None:
            self.game.katrain.log(
                f"[{self.strategy_name}] コウ脱出: 選択手 {chosen['move']} を測れないため打ち切ります", OUTPUT_INFO
            )
            return chosen, None
        listed = " ".join("{}(p{:.4f})".format(c["move"], c.get("prior", 0.0)) for c in shortlist)
        incumbent_per_stone = f"（{incumbent['value'] / len(stones):+.2f}/子）" if stones else ""
        self.game.katrain.log(
            # トリガーは「目数ガード内が全てコウ経路」だけではない（役割が読めるなら clean な
            # 対抗馬が居ても走る＝case T、格下げ先が詰碁を解いていなくても走る＝case V）ので、
            # 共通する事実（コウの選択手を格下げできなかった）を書く
            f"[{self.strategy_name}] コウ脱出: コウの選択手を格下げできなかったため、root が読まなかった "
            f"policy 上位 {listed} を同深さ{visits}visits で測ります"
            f"（選択手 {chosen['move']} の検証値{incumbent['value']:+.2f}{incumbent_per_stone}、"
            f"成否は役割石{len(stones)}子の1子平均 >= {success_ownership}、tolerance={tolerance}）",
            OUTPUT_INFO,
        )
        # 独立な子局面なので全員分を並列で測る（評価順・採用規則は従来どおり）
        shortlist_verdicts = self._child_verdicts([c["move"] for c in shortlist], stones, player_sign, visits)
        best = None
        for cand in shortlist:
            verdict = shortlist_verdicts.get(cand["move"])
            if verdict is None:
                continue
            # 相対条件（コウの incumbent に劣りすぎない）の前に、**その手で詰碁が成立して
            # いるか**を絶対値で見る。incumbent 自身が失敗していると相対条件は退化して
            # ノイズ幅で1手を選んでしまう（`tsumego_ko_escape_succeeds` 参照＝case F）。
            # 採用バーは確認レベル（`TSUMEGO_KO_ESCAPE_ADOPT_CONFIRM`）＝閾値すれすれの
            # ノイズ成立でコウの選択手を捨てない（校正済みの正しい採用は +0.99/+1.00）
            adopt_bar = max(success_ownership, TSUMEGO_KO_ESCAPE_ADOPT_CONFIRM)
            succeeds = tsumego_ko_escape_succeeds(verdict["value"], len(stones), adopt_bar)
            accepted = (
                not verdict["ko"]
                and succeeds
                and tsumego_ko_escape_accepts(verdict["value"], incumbent["value"], tolerance)
            )
            if verdict["ko"]:
                reason = f"コウ経路（{verdict['ko_reply']}）"
            elif not succeeds:
                reason = f"詰碁が成立していない（採用バー={adopt_bar}＝確認レベル）"
            elif accepted:
                reason = "採用候補"
            else:
                reason = f"コウの選択手に tolerance={tolerance} 超えて劣る"
            per_stone = f"（{verdict['value'] / len(stones):+.2f}/子）" if stones else ""
            self.game.katrain.log(
                f"[{self.strategy_name}] コウ脱出: {cand['move']} 検証値{verdict['value']:+.2f}{per_stone} "
                f"目数{verdict['lead']:+.2f} → {reason}",
                OUTPUT_INFO,
            )
            if accepted and (best is None or verdict["value"] > best[0]):
                best = (verdict["value"], cand)
        if best is None:
            self.game.katrain.log(
                f"[{self.strategy_name}] コウ脱出: 無条件で成立する手が無いためコウの {chosen['move']} を維持します",
                OUTPUT_INFO,
            )
            return chosen, None
        self.game.katrain.log(
            f"[{self.strategy_name}] コウ脱出: 無条件の {best[1]['move']}（検証値{best[0]:+.2f}）を採用します"
            f"（詰碁の順序: 無条件 > コウ。root では v{best[1].get('visits', 0)}/pt{best[1]['pointsLost']:+.2f} で"
            f"読まれていなかった手）",
            OUTPUT_INFO,
        )
        return best[1], best[0]

    def _verified_choice(
        self,
        incumbent,
        challengers,
        stones,
        player_sign,
        incumbent_label="目数最善",
        margin=None,
        fallback=None,
        role_context=None,
    ):
        """incumbent と挑戦者たちを同じ深さで測り直し、margin 超えで上回る最良の挑戦者に覆す。

        gain は1本の root 探索の movesOwnership から取るので候補ごとに探索の深さが違い、浅い手ほど
        ownership が未決着側へドリフトする（実測 case F: N7 が 214-307visits で +2.70〜+9.10、
        同じ手を 637visits まで探索すると +0.06 に消えた）。そこで子局面を同 visits で解析し直し、
        対象石の ownership を**絶対値**で直接比較する（root 差分は基準が揃わないので使えない）。
        実測 case F（各1800visits）: N8 -26.60 > N7 -26.91 で正解が残る。

        挑戦者が複数のときは全員を測り、incumbent を margin 超えて上回った中の最良を採る
        （実測 case F2: gain 1位のノイズ手 N9 は検証 -26.9 で落ち、2位の本物 N11 -17.1 が
        incumbent J11 -19.4 を上回って採用される。トップ1指名では N9 の影で N11 が消えた）。

        検証が実行できない場合（局面を再現できない・incumbent が解析できない等）は fallback
        （＝呼び出し時点の選択）を返す。個別の挑戦者が打てない・解析できない場合はその挑戦者
        だけ飛ばす。
        """
        settings = self.settings or {}
        if fallback is None:
            fallback = challengers[0]
        if not settings.get("gain_verify", True):
            return fallback
        visits = int(settings.get("gain_verify_visits", TSUMEGO_GAIN_VERIFY_VISITS))
        if margin is None:
            margin = float(settings.get("gain_verify_margin", TSUMEGO_GAIN_VERIFY_MARGIN))
        sim = tsumego_simulation_game(self.game, self.cn)
        if sim is None:
            self.game.katrain.log(f"[{self.strategy_name}] 同深さ検証: 局面を再現できないため省略", OUTPUT_DEBUG)
            return fallback
        base = sim.current_node
        # 独立な子局面のクエリは全員分を発行してからまとめて待つ（内容不変で待ちは最長1本ぶん）
        handles = {}
        for cand in [incumbent] + challengers:
            if cand["move"] in handles:
                continue
            sim.set_current_node(base)
            try:
                node = sim.play(Move.from_gtp(cand["move"], player=self.cn.next_player))
            except IllegalMoveException:
                continue
            handles[cand["move"]] = self._start_region_root(node, visits, ownership=True)
        self._wait_region_roots(handles.values())
        values = {}
        owners = {}
        for move_gtp, handle in handles.items():
            root = handle.get("root")
            if root is None or root.get("ownership") is None:
                continue
            values[move_gtp] = tsumego_absolute_ownership(
                root["ownership"], stones, self.game.board_size, player_sign
            )
            owners[move_gtp] = root["ownership"]
        if incumbent["move"] not in values:
            return fallback
        incumbent_value = values[incumbent["move"]]
        # 役割石の成立判定（覆しのブロック専用）: 全リージョン石の合計（values）は「どの手が
        # 詰碁を解くか」を表現しない（spec 追記36）ため、**incumbent が役割石で成立していて
        # 挑戦者が成立していない**ときだけ覆しを止める。片側（挑戦者の成立要求）だけのゲートは
        # 実測でレンジが重なり却下済み（.claude/rules/tsumego.md「救済の採用に…ゲートを掛けない」）だが、
        # この両側条件は方向が逆＝**新しい覆しを許可することは決してなく**、既に成立している
        # 選択を捨てる覆しだけを止める（実測 2026-08-13 回答帳リプレイ 62a94083: 正解 A7
        # +0.99/子 を合計スケール差 +5.33 の B4 −0.56/子 が置き換えて誤答 ／ fad4fe69: B8
        # +0.53/子 → C10 +0.39/子）。校正済みの正しい覆し（G2/H/F2 等）は incumbent 側が
        # 失敗している（だから覆しが要る）のでこのゲートを素通りする
        role_success = None
        ctx_own = ctx_opp = ctx_attacks = ctx_threshold = None
        if role_context is not None and incumbent["move"] in owners:
            ctx_own, ctx_opp, ctx_attacks, ctx_threshold = role_context
            role_success = tsumego_success_ownership(
                owners[incumbent["move"]], ctx_own, ctx_opp, self.game.board_size, player_sign, ctx_attacks
            )
        best = None
        for cand in challengers:
            value = values.get(cand["move"])
            if value is None:
                continue
            confirmed = tsumego_override_confirmed(value, incumbent_value, margin)
            if confirmed and role_success is not None and role_success >= ctx_threshold:
                cand_success = (
                    tsumego_success_ownership(
                        owners[cand["move"]], ctx_own, ctx_opp, self.game.board_size, player_sign, ctx_attacks
                    )
                    if cand["move"] in owners
                    else None
                )
                if cand_success is not None and cand_success < ctx_threshold:
                    self.game.katrain.log(
                        f"[{self.strategy_name}] 同深さ検証: {cand['move']} は合計スケールで上回るが、"
                        f"{incumbent_label} {incumbent['move']} は役割石で{role_success:+.2f}/子＝成立、"
                        f"{cand['move']} は{cand_success:+.2f}/子＝不成立のため覆しません"
                        f"（成立している選択をクラス下位の手に差し替えない）",
                        OUTPUT_INFO,
                    )
                    confirmed = False
            self.game.katrain.log(
                f"[{self.strategy_name}] 同深さ検証({visits}visits): {cand['move']} {value:+.2f} "
                f"vs {incumbent_label} {incumbent['move']} {incumbent_value:+.2f}"
                f"（差{value - incumbent_value:+.2f} / margin={margin}）→ "
                f"{'採用候補' if confirmed else '却下'}",
                OUTPUT_INFO,
            )
            if confirmed and (best is None or value > best[0]):
                best = (value, cand)
        if best is None:
            self.game.katrain.log(
                f"[{self.strategy_name}] 同深さ検証: 全挑戦者が却下、{incumbent_label} {incumbent['move']} を維持",
                OUTPUT_INFO,
            )
            return incumbent
        self.game.katrain.log(
            f"[{self.strategy_name}] 同深さ検証: {best[1]['move']}（検証値{best[0]:+.2f}）を採用", OUTPUT_INFO
        )
        return best[1]

    def _pick_ko_win_move(self, candidate_moves, min_visits, player_sign, solver_attacks=None):
        """コウに持ち込める手があり、コウに勝った局面が通常の最善手より良ければその手を返す。

        詰碁ではコウダテがあるものとして正解が決まる（コウにできればそれが最大の成果）。
        枠の中では攻め方のコウダテが乏しく KataGo は「コウは守り側が勝つ」と読むため、
        殺せないセキ等を選んでしまう（実測 2026-07-30: 正解のコウ手 -21.7目 / セキ -12.3目 /
        コウを勝った局面 +8.1目）。コウの手だけ取り返した後の局面で評価して慣習に合わせる。

        **これは攻め方の話**（攻め: 無条件死 > コウ > セキ）。守り方の順序は 無条件生き >
        セキ > コウ で、コウはセキの**下**なので持ち上げてはいけない。振り分けは
        `tsumego_already_succeeded` の成功判定に委ねる: 役割が分かっていればセキも
        「自石が生きている＝成功」と読まれ、この機構ごとスキップされる（`solver_attacks`）。
        """
        settings = self.settings or {}
        if not settings.get("ko_win_assumption", True):
            self.game.katrain.log(f"[{self.strategy_name}] コウ判定: ko_win_assumption=false のため省略", OUTPUT_DEBUG)
            return None
        playable = [c for c in candidate_moves if c.get("move") and c["move"] != "pass"]
        searched = [c for c in playable if c.get("visits", 0) >= min_visits]
        if not searched:
            return None
        # 通常最善は信頼できる候補（min_visits 以上）から取る。一方コウの検査自体は構造判定で、
        # 評価も別途取り直すので visits の下限を課さない（探索分散で正解手が数 visits に
        # 沈むことがあり、そこで検査対象から外すと詰碁の慣習が効かなくなる）
        best_normal = max(player_sign * c["scoreLead"] for c in searched)
        success_lead = float(settings.get("ko_success_lead", TSUMEGO_SUCCESS_LEAD))
        own_stones, opponent_stones = tsumego_region_stones_by_player(
            self.game.stones, self.game.region_of_interest, self.cn.next_player
        )
        success_own = tsumego_success_ownership(
            self.cn.ownership, own_stones, opponent_stones, self.game.board_size, player_sign, solver_attacks
        )
        measured = {True: "相手石", False: "自石", None: "自石・相手石の厳しいほう"}[solver_attacks]
        order_text = {
            True: "攻め方なので 無条件死 > コウ > セキ",
            False: "守り方なので 無条件生き > セキ > コウ",
            None: "役割不明（攻め方の順序 無条件 > コウ > セキ で動く）",
        }[solver_attacks]
        own_text = "n/a" if success_own is None else f"{measured} {success_own:+.2f}/子"
        success_own_threshold = float(settings.get("ko_success_ownership", TSUMEGO_SUCCESS_OWNERSHIP))
        if tsumego_already_succeeded(best_normal, success_lead, success_own, success_own_threshold):
            # 無条件に成功できるならコウは慣習上の格下げ。解析1本も節約できる
            self.game.katrain.log(
                f"[{self.strategy_name}] コウ判定: 通常最善{best_normal:+.2f}目・関係石 ownership {own_text} で"
                f"既に成功しているため省略（ko_success_lead={success_lead}、"
                f"ko_success_ownership={success_own_threshold}。{order_text}）",
                OUTPUT_INFO,
            )
            return None
        if best_normal > success_lead:
            # 目数は成功と言っているが ownership が同意しない。枠の代償地帯が未決着でスコアが
            # 詰碁から切り離されている局面（実測 case Q: +10.45目・相手石 −0.99/子）なので、
            # スキップせずコウ機構を走らせる（保険は ko_win_margin）
            self.game.katrain.log(
                f"[{self.strategy_name}] コウ判定: 通常最善{best_normal:+.2f}目は成功と言っているが"
                f"関係石 ownership {own_text} が ko_success_ownership={success_own_threshold} に届かないため"
                f"省略しません（枠の代償地帯が未決着でスコアが詰碁から切り離されている可能性）",
                OUTPUT_INFO,
            )
        player = self.cn.next_player
        ko_visits = int(settings.get("ko_win_visits", 800))
        ko_margin = float(settings.get("ko_win_margin", TSUMEGO_KO_MARGIN))
        pending = []
        checked = 0
        for cand in sorted(playable, key=lambda c: -c.get("visits", 0)):
            if checked >= _TSUMEGO_KO_MAX_CANDIDATES:
                break
            move = Move.from_gtp(cand["move"], player=player)
            ko_node = tsumego_ko_win_node(self.game, self.cn, move)
            if ko_node is None:
                continue
            checked += 1
            # コウ形の候補は互いに独立なので解析を並列に発行する（評価順・採用は従来どおり）
            pending.append((cand, move, self._start_region_root(ko_node, ko_visits, ownership=False)))
        self._wait_region_roots([handle for _, _, handle in pending])
        best = None
        for cand, move, handle in pending:
            root = handle.get("root")
            if root is None:
                continue
            value = player_sign * root["lead"]
            self.game.katrain.log(
                f"[{self.strategy_name}] コウ判定: {move.gtp()} 通常{player_sign * cand['scoreLead']:+.2f}目 → "
                f"コウ勝ち前提{value:+.2f}目（通常の最善は{best_normal:+.2f}目）",
                OUTPUT_INFO,
            )
            if best is None or value > best[0]:
                best = (value, move, cand)
        if best is None:
            self.game.katrain.log(
                f"[{self.strategy_name}] コウ判定: 候補{len(playable)}手にコウの形なし", OUTPUT_DEBUG
            )
            return None
        if not tsumego_ko_beats_normal(best[0], best_normal, ko_margin):
            self.game.katrain.log(
                f"[{self.strategy_name}] コウ判定: {best[1].gtp()} のコウ勝ち前提{best[0]:+.2f}目は"
                f"通常最善{best_normal:+.2f}目を ko_win_margin={ko_margin} 超えて上回らないため不採用"
                f"（差{best[0] - best_normal:+.2f}目）",
                OUTPUT_INFO,
            )
            return None
        value, move, cand = best
        # 採用直前の最終確認: 通常評価の最善手が**子局面の同深さ検証**で既に成立しているなら、
        # コウは慣習上の格下げなので採らない（攻め: 無条件死 > コウ ／ 守り: セキ > コウ）。
        # 冒頭の成功判定は root のスコア＋root ownership で振るうが、枠の代償地帯が未決着の
        # 局面では root のスコアが詰碁から切り離されて**負に出る**ため素通りする（実測
        # 2026-08-13 回答帳リプレイ b5553318・守り方 d8: 通常最善 B2 の root lead −5.78目で
        # スキップされず、コウ勝ち前提 +23.96目の A1 を採って誤答。B2 の子局面は役割石
        # +0.99/子＝無条件で生きていた）。コウ採用が確定した手番だけ解析1本増える。校正済みの
        # コウ採用（case H/M/Q）は通常最善が本当に失敗している＝子局面でも成立せず挙動不変。
        # 役割が読めない盤では走らせない（own+opp の合算平均はどちらの成功も表現しないため）
        if solver_attacks is not None:
            best_normal_cand = max(searched, key=lambda c: player_sign * c["scoreLead"])
            role_stones = tsumego_role_stones(own_stones, opponent_stones, solver_attacks)
            if role_stones:
                verify_visits = int(settings.get("gain_verify_visits", TSUMEGO_GAIN_VERIFY_VISITS))
                verdict = self._region_child_verdict(
                    best_normal_cand["move"],
                    role_stones,
                    player_sign,
                    verify_visits,
                    wide_root_noise=TSUMEGO_KO_SCREEN_WIDE_ROOT_NOISE,
                )
                if verdict is not None and tsumego_ko_escape_succeeds(
                    verdict["value"], len(role_stones), success_own_threshold
                ):
                    self.game.katrain.log(
                        f"[{self.strategy_name}] コウ判定: 通常最善 {best_normal_cand['move']} は"
                        f"子局面の同深さ{verify_visits}visitsで役割石{len(role_stones)}子 "
                        f"{verdict['value'] / len(role_stones):+.2f}/子＝無条件に成立しているため"
                        f"コウ {move.gtp()} は採用しません（root スコア{best_normal:+.2f}目は"
                        f"枠の代償地帯が未決着で詰碁から切り離されている）",
                        OUTPUT_INFO,
                    )
                    return None
        self.game.katrain.log(
            f"[{self.strategy_name}] Final decision: {move.gtp()} "
            f"（コウ勝ち前提{value:+.2f}目 > 通常最善{best_normal:+.2f}目、差{value - best_normal:+.2f}目 > "
            f"ko_win_margin={ko_margin}、pointsLost={cand['pointsLost']:+.2f}, ko_win_visits={ko_visits}）",
            OUTPUT_INFO,
        )
        return move, f"詰碁戦略: {move.gtp()} でコウに持ち込む（コウ勝ち前提 {value:+.2f}目）"

    def _analyze_score_lead(self, node, visits, timeout=60.0):
        """使い捨てノードを解析して root の scoreLead（黒視点）だけ取る。取れなければ None"""
        root = self._analyze_region_root(node, visits, ownership=False, timeout=timeout)
        return None if root is None else root["lead"]

    def _start_region_root(self, node, visits, ownership=False, until_depth=None, wide_root_noise=None):
        """リージョン限定解析を**発行だけして待たない**。結果ハンドル（dict）を返す。

        KataGo は `numAnalysisThreads`(=12) 本のクエリを並列に処理できるのに、1本ずつ発行して
        完了を待つと選択則の追加解析（同深さ検証・コウ経路検査・脱出・格上げ・コウ勝ち評価）が
        全部直列になる。独立な子局面のクエリは全員分を発行してから `_wait_region_roots` で
        まとめて待つ＝クエリ内容・判定順序は一切変えず wall time だけ縮める（並列実行が
        クエリ結果に与える影響は GPU を分け合って遅くなることだけで、探索木・NN 評価値は
        変わらない。E2E 回帰 2026-07-31 で全ケース不変を確認）。
        """
        engine = self.game.engines[self.cn.next_player]
        result = {"_visits": visits}
        engine.request_analysis(
            node,
            callback=lambda analysis, partial_result: (
                None
                if partial_result
                else result.setdefault(
                    "root",
                    {
                        "lead": analysis["rootInfo"]["scoreLead"],
                        "ownership": analysis.get("ownership"),
                        "moves": analysis.get("moveInfos"),
                    },
                )
            ),
            error_callback=lambda error: result.setdefault("error", error),
            visits=visits,
            time_limit=False,
            ownership=ownership,
            region_of_interest=self.game.region_of_interest,
            region_until_depth=until_depth,
            extra_settings=region_analysis_extra_settings(
                visits,
                getattr(self.game, "region_analysis_wide_root_noise", REGION_ANALYSIS_WIDE_ROOT_NOISE)
                if wide_root_noise is None
                else wide_root_noise,
            ),
            priority=PRIORITY_EXTRA_AI_QUERY,
        )
        return result

    def _wait_region_roots(self, handles, timeout=60.0):
        """`_start_region_root` のハンドル群が全部返るまで待つ（並列に走るので待ちは最長1本ぶん）。

        タイムアウト予算はバッチ本数でスケールする＝直列版（1本あたり timeout 秒）より先に
        諦めない。通常は全ハンドルが数秒で揃って即抜けするので、この上限に意味が出るのは
        エンジンが劣化した異常時だけ。
        """
        handles = list(handles)
        deadline = time.time() + timeout * max(1, len(handles))
        while time.time() < deadline and any("root" not in h and "error" not in h for h in handles):
            self.raise_if_discarded()
            time.sleep(0.02)
        for h in handles:
            if "root" not in h:
                self.game.katrain.log(
                    f"[{self.strategy_name}] 追加解析に失敗しました（{h.get('_visits')}visits）", OUTPUT_INFO
                )

    def _analyze_region_root(self, node, visits, ownership=False, timeout=60.0, until_depth=None, wide_root_noise=None):
        """使い捨てノードをリージョン限定で解析し root の {lead(黒視点), ownership} を返す。

        本譜の解析と同じリージョン・wideRootNoise で撃つ（条件を変えると本譜の候補評価と
        比較できなくなる）。取れなければ None。

        `until_depth` はリージョン外を禁じる深さ。既定（None=1）は本譜と同じで root の着手選択
        だけを縛る。**PV の内容を証拠に使う呼び出しだけ** `TSUMEGO_KO_REGION_UNTIL_DEPTH` を渡す
        （untilDepth=1 の PV は ply2 以降で枠へ手抜きし、コウが現れない）。

        `wide_root_noise` も同じく**応手の並びを証拠に使う呼び出しだけ**が 0 を渡す
        （`TSUMEGO_KO_SCREEN_WIDE_ROOT_NOISE`）。既定（None）は本譜と同じ設定。

        複数の独立な子局面を測るときはこれを1本ずつ呼ばず、`_start_region_root` +
        `_wait_region_roots` で並列に撃つこと（内容は同一で待ちだけ縮む）。
        """
        handle = self._start_region_root(
            node, visits, ownership=ownership, until_depth=until_depth, wide_root_noise=wide_root_noise
        )
        self._wait_region_roots([handle], timeout=timeout)
        return handle.get("root")


@register_strategy(AI_POLICY)
class PolicyStrategy(AIStrategy):
    """Policy strategy - plays the top move suggested by policy network"""
    
    def generate_move(self) -> Tuple[Move, str]:
        self.game.katrain.log(f"[PolicyStrategy] Starting move generation", OUTPUT_DEBUG)
        self.wait_for_analysis()
        
        # Ensure policy is available
        if not self.cn.policy:
            self.game.katrain.log(f"[PolicyStrategy] No policy data available, falling back to DefaultStrategy", OUTPUT_DEBUG)
            return DefaultStrategy(self.game, self.settings).generate_move()
        
        policy_moves = self.cn.policy_ranking
        pass_policy = self.cn.policy[-1]
        
        self.game.katrain.log(f"[PolicyStrategy] Got {len(policy_moves)} policy moves", OUTPUT_DEBUG)
        self.game.katrain.log(f"[PolicyStrategy] Current move depth: {self.cn.depth}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[PolicyStrategy] Opening moves setting: {self.settings.get('opening_moves', 0)}", OUTPUT_DEBUG)
        
        # Log top 5 policy moves
        self.game.katrain.log(f"[PolicyStrategy] Top 5 policy moves:", OUTPUT_DEBUG)
        for i, (prob, move) in enumerate(policy_moves[:5]):
            self.game.katrain.log(f"[PolicyStrategy] #{i+1}: {move.gtp()} - {prob:.2%}", OUTPUT_DEBUG)
        
        self.game.katrain.log(f"[PolicyStrategy] Pass policy: {pass_policy:.2%}", OUTPUT_DEBUG)
        
        # Check for pass in top 5
        top_5_pass = any([polmove[1].is_pass for polmove in policy_moves[:5]])
        self.game.katrain.log(f"[PolicyStrategy] Pass in top 5: {top_5_pass}", OUTPUT_DEBUG)
        
        # Handle opening moves override
        if self.cn.depth <= self.settings.get("opening_moves", 0):
            self.game.katrain.log(f"[PolicyStrategy] In opening phase, using WeightedStrategy instead", OUTPUT_DEBUG)
            weighted_settings = {
                "pick_override": 0.9, 
                "weaken_fac": 1, 
                "lower_bound": 0.02
            }
            self.game.katrain.log(f"[PolicyStrategy] Weighted settings: {weighted_settings}", OUTPUT_DEBUG)
            return WeightedStrategy(self.game, weighted_settings).generate_move()
        
        # Check for pass in top 5
        if top_5_pass:
            aimove = policy_moves[0][1]
            self.game.katrain.log(f"[PolicyStrategy] Playing top move {aimove.gtp()} because pass in top 5", OUTPUT_DEBUG)
            ai_thoughts = "Playing top one because one of them is pass."
            return aimove, ai_thoughts
        
        # Otherwise play top policy move
        aimove = policy_moves[0][1]
        self.game.katrain.log(f"[PolicyStrategy] Playing top policy move {aimove.gtp()} with probability {policy_moves[0][0]:.2%}", OUTPUT_DEBUG)
        ai_thoughts = f"Playing top policy move {aimove.gtp()}."
        
        self.game.katrain.log(f"[PolicyStrategy] Final decision: {aimove.gtp()}", OUTPUT_DEBUG)
        return aimove, ai_thoughts

@register_strategy(AI_WEIGHTED)
class WeightedStrategy(AIStrategy):
    """Weighted strategy - weights moves based on policy and a weakening factor"""
    
    def generate_move(self) -> Tuple[Move, str]:
        self.game.katrain.log(f"[WeightedStrategy] Starting move generation", OUTPUT_DEBUG)
        self.wait_for_analysis()
        
        # Ensure policy is available
        if not self.cn.policy:
            self.game.katrain.log(f"[WeightedStrategy] No policy data available, falling back to DefaultStrategy", OUTPUT_DEBUG)
            return DefaultStrategy(self.game, self.settings).generate_move()
        
        policy_moves = self.cn.policy_ranking
        pass_policy = self.cn.policy[-1]
        
        self.game.katrain.log(f"[WeightedStrategy] Got {len(policy_moves)} policy moves", OUTPUT_DEBUG)
        
        # Log top 5 policy moves
        self.game.katrain.log(f"[WeightedStrategy] Top 5 policy moves:", OUTPUT_DEBUG)
        for i, (prob, move) in enumerate(policy_moves[:5]):
            self.game.katrain.log(f"[WeightedStrategy] #{i+1}: {move.gtp()} - {prob:.2%}", OUTPUT_DEBUG)
        
        self.game.katrain.log(f"[WeightedStrategy] Pass policy: {pass_policy:.2%}", OUTPUT_DEBUG)
        
        # Check for pass in top 5
        top_5_pass = any([polmove[1].is_pass for polmove in policy_moves[:5]])
        self.game.katrain.log(f"[WeightedStrategy] Pass in top 5: {top_5_pass}", OUTPUT_DEBUG)
        
        # Get override threshold
        override = self.settings.get("pick_override", 0.0)
        self.game.katrain.log(f"[WeightedStrategy] Override threshold: {override:.2%}", OUTPUT_DEBUG)
        
        # Check if we should override with top move
        override_move, override_thoughts = self.should_play_top_move(
            policy_moves, 
            top_5_pass,
            override=override
        )
        
        if override_move:
            self.game.katrain.log(f"[WeightedStrategy] Using override move: {override_move.gtp()}", OUTPUT_DEBUG)
            return override_move, override_thoughts
        
        # Apply weighted policy move selection
        lower_bound = self.settings.get("lower_bound", 0.02)
        weaken_fac = self.settings.get("weaken_fac", 1.0)
        
        self.game.katrain.log(f"[WeightedStrategy] Using weighted selection with lower_bound={lower_bound:.2%}, weaken_fac={weaken_fac}", OUTPUT_DEBUG)
        
        # Generate list of weighted coordinates
        weighted_coords = [
            (pv, pv ** (1 / weaken_fac), move) for pv, move in policy_moves if pv > lower_bound and not move.is_pass
        ]
        
        self.game.katrain.log(f"[WeightedStrategy] Found {len(weighted_coords)} moves above lower bound", OUTPUT_DEBUG)
        
        if weighted_coords:
            self.game.katrain.log(f"[WeightedStrategy] Performing weighted selection", OUTPUT_DEBUG)
            top = weighted_selection_without_replacement(weighted_coords, 1)[0]
            move = top[2]
            prob = top[0]
            
            self.game.katrain.log(f"[WeightedStrategy] Selected move {move.gtp()} with probability {prob:.2%}", OUTPUT_DEBUG)
            ai_thoughts = f"Playing policy-weighted random move {move.gtp()} ({prob:.1%}) from {len(weighted_coords)} moves above lower_bound of {lower_bound:.1%}."
        else:
            move = policy_moves[0][1]
            self.game.katrain.log(f"[WeightedStrategy] No moves above lower bound, playing top policy move {move.gtp()}", OUTPUT_DEBUG)
            ai_thoughts = f"Playing top policy move because no non-pass move > above lower_bound of {lower_bound:.1%}."
        
        self.game.katrain.log(f"[WeightedStrategy] Final decision: {move.gtp()}", OUTPUT_DEBUG)
        return move, ai_thoughts

class PickBasedStrategy(AIStrategy):
    """Base class for pick-based strategies"""
    
    def get_n_moves(self, legal_policy_moves):
        """Calculate the number of moves to consider"""
        board_squares = self.game.board_size[0] * self.game.board_size[1]
        
        if self.settings.get("pick_frac") is not None:
            n_moves = max(1, int(self.settings["pick_frac"] * len(legal_policy_moves) + self.settings["pick_n"]))
            self.game.katrain.log(f"[{self.strategy_name}] Calculated n_moves={n_moves} from pick_frac={self.settings['pick_frac']}, pick_n={self.settings['pick_n']}, legal_moves={len(legal_policy_moves)}", OUTPUT_DEBUG)
        else:
            n_moves = 1  # Default
            self.game.katrain.log(f"[{self.strategy_name}] Using default n_moves={n_moves} (no pick_frac in settings)", OUTPUT_DEBUG)
            
        return n_moves
    
    def generate_weighted_coords(self, legal_policy_moves, policy_grid, size):
        """Generate weighted coordinates for selection"""
        self.game.katrain.log(f"[{self.strategy_name}] Generating weighted coordinates (default equal weights implementation)", OUTPUT_DEBUG)
        
        # Default implementation for AI_PICK - equal weights
        weighted_coords = [
            (policy_grid[y][x], 1, x, y)
            for x in range(size[0])
            for y in range(size[1])
            if policy_grid[y][x] > 0
        ]
        
        self.game.katrain.log(f"[{self.strategy_name}] Generated {len(weighted_coords)} weighted coordinates", OUTPUT_DEBUG)
        
        if weighted_coords:
            top5 = heapq.nlargest(5, weighted_coords, key=lambda t: t[0])
            self.game.katrain.log(f"[{self.strategy_name}] Top 5 weighted coordinates by policy value:", OUTPUT_DEBUG)
            for i, (pol, wt, x, y) in enumerate(top5):
                self.game.katrain.log(f"[{self.strategy_name}] #{i+1}: ({x},{y}) - policy={pol:.2%}, weight={wt}", OUTPUT_DEBUG)
                
        return weighted_coords, "Generated equal weights for all moves. "
    
    def handle_endgame(self, legal_policy_moves, policy_grid, size):
        """Handle special endgame case"""
        board_squares = size[0] * size[1]
        endgame_threshold = self.settings.get("endgame", 0.75) * board_squares
        
        self.game.katrain.log(f"[{self.strategy_name}] Checking endgame condition: move depth {self.cn.depth} vs threshold {endgame_threshold}", OUTPUT_DEBUG)
        
        if self.cn.depth > endgame_threshold:
            self.game.katrain.log(f"[{self.strategy_name}] In endgame phase (move {self.cn.depth} > {endgame_threshold})", OUTPUT_DEBUG)
            
            weighted_coords = [(pol, 1, *mv.coords) for pol, mv in legal_policy_moves]
            ai_thoughts = f"Generated equal weights as move number >= {self.settings['endgame'] * size[0] * size[1]}. "
            
            n_moves = int(max(self.get_n_moves(legal_policy_moves), len(legal_policy_moves) // 2))
            self.game.katrain.log(f"[{self.strategy_name}] Using endgame n_moves={n_moves}", OUTPUT_DEBUG)
            
            self.game.katrain.log(f"[{self.strategy_name}] Generated {len(weighted_coords)} weighted coordinates for endgame", OUTPUT_DEBUG)
            
            return weighted_coords, ai_thoughts, n_moves, True
            
        self.game.katrain.log(f"[{self.strategy_name}] Not in endgame phase yet", OUTPUT_DEBUG)
        return None, "", None, False
    
    def select_from_weighted_coords(self, weighted_coords, n_moves, pass_policy):
        """Select moves from weighted coordinates"""
        self.game.katrain.log(f"[{self.strategy_name}] Selecting from {len(weighted_coords)} weighted coordinates, n_moves={n_moves}", OUTPUT_DEBUG)
        
        # Perform weighted selection
        pick_moves = weighted_selection_without_replacement(weighted_coords, n_moves)
        self.game.katrain.log(f"[{self.strategy_name}] Picked {len(pick_moves)} moves", OUTPUT_DEBUG)
        
        if pick_moves:
            # Get top 5 from picked moves
            top_picked = heapq.nlargest(5, pick_moves)
            self.game.katrain.log(f"[{self.strategy_name}] Top 5 after selection:", OUTPUT_DEBUG)
            for i, (p, wt, x, y) in enumerate(top_picked):
                self.game.katrain.log(f"[{self.strategy_name}] #{i+1}: ({x},{y}) - policy={p:.2%}, weight={wt}", OUTPUT_DEBUG)
            
            # Convert to move objects
            new_top = [
                (p, Move((x, y), player=self.cn.next_player)) for p, wt, x, y in top_picked
            ]
            
            aimove = new_top[0][1]
            ai_thoughts = f"Top 5 among these were {fmt_moves(new_top)} and picked top {aimove.gtp()}. "
            
            self.game.katrain.log(f"[{self.strategy_name}] Top picked move: {aimove.gtp()} ({new_top[0][0]:.2%})", OUTPUT_DEBUG)
            self.game.katrain.log(f"[{self.strategy_name}] Pass policy: {pass_policy:.2%}", OUTPUT_DEBUG)
            
            # Check if pass is better
            if new_top[0][0] < pass_policy:
                self.game.katrain.log(f"[{self.strategy_name}] Pass policy {pass_policy:.2%} is better than top move {aimove.gtp()} ({new_top[0][0]:.2%}), switching to top policy move", OUTPUT_DEBUG)
                
                policy_moves = self.cn.policy_ranking
                top_policy_move = policy_moves[0][1]
                
                ai_thoughts += f"But found pass ({pass_policy:.2%} to be higher rated than {aimove.gtp()} ({new_top[0][0]:.2%}) so will play top policy move instead."
                aimove = top_policy_move
                
                self.game.katrain.log(f"[{self.strategy_name}] Final move (after pass check): {aimove.gtp()}", OUTPUT_DEBUG)
            else:
                self.game.katrain.log(f"[{self.strategy_name}] Top move is better than pass, keeping it", OUTPUT_DEBUG)
        else:
            self.game.katrain.log(f"[{self.strategy_name}] No moves selected, falling back to top policy move", OUTPUT_DEBUG)
            
            policy_moves = self.cn.policy_ranking
            top_policy_move = policy_moves[0][1]
            aimove = top_policy_move
            
            ai_thoughts = f"Pick policy strategy failed to find legal moves, so is playing top policy move {aimove.gtp()}."
            
            self.game.katrain.log(f"[{self.strategy_name}] Final move (fallback): {aimove.gtp()}", OUTPUT_DEBUG)
            
        return aimove, ai_thoughts
    
    def generate_move(self) -> Tuple[Move, str]:
        self.game.katrain.log(f"[{self.strategy_name}] Starting move generation", OUTPUT_DEBUG)
        self.wait_for_analysis()
        
        # Ensure policy is available
        if not self.cn.policy:
            self.game.katrain.log(f"[{self.strategy_name}] No policy data available, falling back to DefaultStrategy", OUTPUT_DEBUG)
            return DefaultStrategy(self.game, self.settings).generate_move()
        
        policy_moves = self.cn.policy_ranking
        pass_policy = self.cn.policy[-1]
        
        self.game.katrain.log(f"[{self.strategy_name}] Got {len(policy_moves)} policy moves", OUTPUT_DEBUG)
        
        # Log top 5 policy moves
        self.game.katrain.log(f"[{self.strategy_name}] Top 5 policy moves:", OUTPUT_DEBUG)
        for i, (prob, move) in enumerate(policy_moves[:5]):
            self.game.katrain.log(f"[{self.strategy_name}] #{i+1}: {move.gtp()} - {prob:.2%}", OUTPUT_DEBUG)
        
        self.game.katrain.log(f"[{self.strategy_name}] Pass policy: {pass_policy:.2%}", OUTPUT_DEBUG)
        
        # Check for pass in top 5
        top_5_pass = any([polmove[1].is_pass for polmove in policy_moves[:5]])
        self.game.katrain.log(f"[{self.strategy_name}] Pass in top 5: {top_5_pass}", OUTPUT_DEBUG)
        
        # Get override settings
        override = self.settings.get("pick_override", 0.0)
        overridetwo = self.settings.get("pick_override_two", 1.0)
        self.game.katrain.log(f"[{self.strategy_name}] Override settings: single={override:.2%}, combined={overridetwo:.2%}", OUTPUT_DEBUG)
        
        # Check if we should override with top move
        override_move, override_thoughts = self.should_play_top_move(
            policy_moves, 
            top_5_pass,
            override=override,
            overridetwo=overridetwo
        )
        
        if override_move:
            self.game.katrain.log(f"[{self.strategy_name}] Using override move: {override_move.gtp()}", OUTPUT_DEBUG)
            return override_move, override_thoughts
        
        # Get legal policy moves
        legal_policy_moves = [(pol, mv) for pol, mv in policy_moves if not mv.is_pass and pol > 0]
        self.game.katrain.log(f"[{self.strategy_name}] Found {len(legal_policy_moves)} legal non-pass policy moves", OUTPUT_DEBUG)
        
        # Create policy grid
# Create policy grid
        size = self.game.board_size
        self.game.katrain.log(f"[{self.strategy_name}] Board size: {size}", OUTPUT_DEBUG)
        policy_grid = var_to_grid(self.cn.policy, size)
        
        # Check for endgame
        end_coords, end_thoughts, end_n_moves, is_endgame = self.handle_endgame(legal_policy_moves, policy_grid, size)
        
        if is_endgame:
            self.game.katrain.log(f"[{self.strategy_name}] Using endgame logic", OUTPUT_DEBUG)
            return self.select_from_weighted_coords(end_coords, end_n_moves, pass_policy)
        
        # Get weighted coordinates
        self.game.katrain.log(f"[{self.strategy_name}] Generating weighted coordinates", OUTPUT_DEBUG)
        weighted_coords, weight_thoughts = self.generate_weighted_coords(legal_policy_moves, policy_grid, size)
        
        # Get number of moves to consider
        n_moves = self.get_n_moves(legal_policy_moves)
        self.game.katrain.log(f"[{self.strategy_name}] Using n_moves={n_moves}", OUTPUT_DEBUG)
        
        ai_thoughts = weight_thoughts + f"Picked {min(n_moves, len(weighted_coords))} random moves according to weights. "
        
        # Select and return move
        self.game.katrain.log(f"[{self.strategy_name}] Selecting move from weighted coordinates", OUTPUT_DEBUG)
        move, thoughts = self.select_from_weighted_coords(weighted_coords, n_moves, pass_policy)
        
        self.game.katrain.log(f"[{self.strategy_name}] Final decision: {move.gtp()}", OUTPUT_DEBUG)
        return move, ai_thoughts + thoughts

@register_strategy(AI_PICK)
class PickStrategy(PickBasedStrategy):
    """Pick strategy - picks a move from a subset of legal moves"""
    
    def generate_move(self) -> Tuple[Move, str]:
        self.game.katrain.log(f"[PickStrategy] Starting move generation using base PickBasedStrategy implementation", OUTPUT_DEBUG)
        return super().generate_move()

    def handle_endgame(self, legal_policy_moves, policy_grid, size):
        return None, "", None, False

@register_strategy(AI_RANK)
class RankStrategy(PickBasedStrategy):
    """Rank strategy - similar to Pick but calibrated based on rank"""
    
    def get_n_moves(self, legal_policy_moves):
        """Calculate n_moves based on rank"""
        self.game.katrain.log(f"[RankStrategy] Calculating n_moves based on rank", OUTPUT_DEBUG)
        
        size = self.game.board_size
        board_squares = size[0] * size[1]
        norm_leg_moves = len(legal_policy_moves) / board_squares
        
        self.game.katrain.log(f"[RankStrategy] Board squares: {board_squares}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[RankStrategy] Legal moves: {len(legal_policy_moves)}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[RankStrategy] Normalized legal moves: {norm_leg_moves:.4f}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[RankStrategy] Kyu rank: {self.settings['kyu_rank']}", OUTPUT_DEBUG)
        
        # Calculate n_moves using the rank formula
        orig_calib_avemodrank = 0.063015 + 0.7624 * board_squares / (
            10 ** (-0.05737 * self.settings["kyu_rank"] + 1.9482)
        )
        
        self.game.katrain.log(f"[RankStrategy] Original calibrated average mod rank: {orig_calib_avemodrank:.4f}", OUTPUT_DEBUG)
        
        exponent_term = (
            3.002 * norm_leg_moves * norm_leg_moves
            - norm_leg_moves
            - 0.034889 * self.settings["kyu_rank"]
            - 0.5097
        )
        self.game.katrain.log(f"[RankStrategy] Exponent term: {exponent_term:.4f}", OUTPUT_DEBUG)
        
        modified_calib_avemodrank = (
            0.3931
            + 0.6559
            * norm_leg_moves
            * math.exp(-1 * exponent_term ** 2)
            - 0.01093 * self.settings["kyu_rank"]
        ) * orig_calib_avemodrank
        
        self.game.katrain.log(f"[RankStrategy] Modified calibrated average mod rank: {modified_calib_avemodrank:.4f}", OUTPUT_DEBUG)
        
        denominator = 1.31165 * (modified_calib_avemodrank + 1) - 0.082653
        self.game.katrain.log(f"[RankStrategy] Denominator: {denominator:.4f}", OUTPUT_DEBUG)
        
        n_moves = board_squares * norm_leg_moves / denominator
        n_moves = max(1, round(n_moves))
        
        self.game.katrain.log(f"[RankStrategy] Calculated n_moves: {n_moves}", OUTPUT_DEBUG)
        
        return n_moves
    
    def should_play_top_move(self, policy_moves, top_5_pass, override=0.0, overridetwo=1.0):
        """Special override logic for rank-based"""
        self.game.katrain.log(f"[RankStrategy] Calculating special override thresholds based on rank", OUTPUT_DEBUG)
        
        size = self.game.board_size
        board_squares = size[0] * size[1]
        legal_policy_moves = [(pol, mv) for pol, mv in policy_moves if not mv.is_pass and pol > 0]
        
        # Parameters for calculating the overrides
        self.game.katrain.log(f"[RankStrategy] Board squares: {board_squares}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[RankStrategy] Legal non-pass moves: {len(legal_policy_moves)}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[RankStrategy] Kyu rank: {self.settings['kyu_rank']}", OUTPUT_DEBUG)
        
        # Calibrated override based on board filling
        ratio = (board_squares - len(legal_policy_moves)) / board_squares
        override = 0.8 * (1 - 0.5 * ratio)
        self.game.katrain.log(f"[RankStrategy] Calculated override: {override:.2%} (from board filling ratio {ratio:.2f})", OUTPUT_DEBUG)
        
        overridetwo = 0.85 + max(0, 0.02 * (self.settings["kyu_rank"] - 8))
        self.game.katrain.log(f"[RankStrategy] Calculated overridetwo: {overridetwo:.2%} (from kyu rank adjustment)", OUTPUT_DEBUG)
        
        # Call the parent class method with calculated overrides
        return super().should_play_top_move(policy_moves, top_5_pass, override, overridetwo)

    def handle_endgame(self, legal_policy_moves, policy_grid, size):
        return None, "", None, False

@register_strategy(AI_INFLUENCE)
class InfluenceStrategy(PickBasedStrategy):
    """Influence strategy - weights moves based on influence (distance from edge)"""
    
    def generate_weighted_coords(self, legal_policy_moves, policy_grid, size):
        """Generate influence-based weights"""
        self.game.katrain.log(f"[InfluenceStrategy] Generating influence-based weights", OUTPUT_DEBUG)
        self.game.katrain.log(f"[InfluenceStrategy] Settings: threshold={self.settings['threshold']}, line_weight={self.settings['line_weight']}", OUTPUT_DEBUG)
        weighted_coords, ai_thoughts = generate_influence_territory_weights(
            AI_INFLUENCE, 
            self.settings, 
            policy_grid, 
            size
        )
        self.game.katrain.log(f"[InfluenceStrategy] Generated {len(weighted_coords)} weighted coordinates", OUTPUT_DEBUG)
        if weighted_coords:
            top5 = heapq.nlargest(5, weighted_coords, key=lambda t: t[0] * t[1])
            self.game.katrain.log(f"[InfluenceStrategy] Top 5 weighted coordinates (by policy*weight):", OUTPUT_DEBUG)
            for i, (pol, wt, x, y) in enumerate(top5):
                self.game.katrain.log(f"[InfluenceStrategy] #{i+1}: ({x},{y}) - policy={pol:.2%}, weight={wt}, combined={pol*wt:.2%}", OUTPUT_DEBUG)
        return weighted_coords, ai_thoughts

@register_strategy(AI_TERRITORY)
class TerritoryStrategy(PickBasedStrategy):
    """Territory strategy - weights moves based on territory (distance from center)"""
    
    def generate_weighted_coords(self, legal_policy_moves, policy_grid, size):
        """Generate territory-based weights"""
        self.game.katrain.log(f"[TerritoryStrategy] Generating territory-based weights", OUTPUT_DEBUG)
        self.game.katrain.log(f"[TerritoryStrategy] Settings: threshold={self.settings['threshold']}, line_weight={self.settings['line_weight']}", OUTPUT_DEBUG)
        weighted_coords, ai_thoughts = generate_influence_territory_weights(
            AI_TERRITORY, 
            self.settings, 
            policy_grid, 
            size
        )
        self.game.katrain.log(f"[TerritoryStrategy] Generated {len(weighted_coords)} weighted coordinates", OUTPUT_DEBUG)
        if weighted_coords:
            top5 = heapq.nlargest(5, weighted_coords, key=lambda t: t[0] * t[1])
            self.game.katrain.log(f"[TerritoryStrategy] Top 5 weighted coordinates (by policy*weight):", OUTPUT_DEBUG)
            for i, (pol, wt, x, y) in enumerate(top5):
                self.game.katrain.log(f"[TerritoryStrategy] #{i+1}: ({x},{y}) - policy={pol:.2%}, weight={wt}, combined={pol*wt:.2%}", OUTPUT_DEBUG)
        return weighted_coords, ai_thoughts

@register_strategy(AI_LOCAL)
class LocalStrategy(PickBasedStrategy):
    """Local strategy - weights moves based on proximity to the last move"""
    
    def generate_move(self) -> Tuple[Move, str]:
        # Handle the case where there's no previous move
        if not (self.cn.move and self.cn.move.coords):
            self.game.katrain.log(f"[LocalStrategy] No previous move with valid coordinates found, falling back to WeightedStrategy", OUTPUT_DEBUG)
            self.game.katrain.log(f"[LocalStrategy] Using default weighted settings: pick_override=0.9, weaken_fac=1, lower_bound=0.02", OUTPUT_DEBUG)
            return WeightedStrategy(self.game, {
                "pick_override": 0.9, 
                "weaken_fac": 1, 
                "lower_bound": 0.02
            }).generate_move()
        
        return super().generate_move()
    
    def generate_weighted_coords(self, legal_policy_moves, policy_grid, size):
        """Generate local-based weights"""
        self.game.katrain.log(f"[LocalStrategy] Generating local-based weights around previous move", OUTPUT_DEBUG)
        self.game.katrain.log(f"[LocalStrategy] Previous move: {self.cn.move.gtp()}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[LocalStrategy] Variance setting: {self.settings['stddev']}", OUTPUT_DEBUG)
        weighted_coords, ai_thoughts = generate_local_tenuki_weights(
            AI_LOCAL, 
            self.settings, 
            policy_grid, 
            self.cn, 
            size
        )
        self.game.katrain.log(f"[LocalStrategy] Generated {len(weighted_coords)} weighted coordinates", OUTPUT_DEBUG)
        if weighted_coords:
            top5 = heapq.nlargest(5, weighted_coords, key=lambda t: t[0] * t[1])
            self.game.katrain.log(f"[LocalStrategy] Top 5 weighted coordinates (by policy*weight):", OUTPUT_DEBUG)
            for i, (pol, wt, x, y) in enumerate(top5):
                self.game.katrain.log(f"[LocalStrategy] #{i+1}: ({x},{y}) - policy={pol:.2%}, weight={wt}, combined={pol*wt:.2%}", OUTPUT_DEBUG)
        return weighted_coords, ai_thoughts

@register_strategy(AI_TENUKI)
class TenukiStrategy(PickBasedStrategy):
    """Tenuki strategy - weights moves based on distance from the last move"""
    
    def generate_move(self) -> Tuple[Move, str]:
        # Handle the case where there's no previous move
        if not (self.cn.move and self.cn.move.coords):
            self.game.katrain.log(f"[TenukiStrategy] No previous move with valid coordinates found, falling back to WeightedStrategy", OUTPUT_DEBUG)
            self.game.katrain.log(f"[TenukiStrategy] Using default weighted settings: pick_override=0.9, weaken_fac=1, lower_bound=0.02", OUTPUT_DEBUG)
            return WeightedStrategy(self.game, {
                "pick_override": 0.9, 
                "weaken_fac": 1, 
                "lower_bound": 0.02
            }).generate_move()
        
        return super().generate_move()
    
    def generate_weighted_coords(self, legal_policy_moves, policy_grid, size):
        """Generate tenuki-based weights"""
        self.game.katrain.log(f"[TenukiStrategy] Generating tenuki-based weights (far from previous move)", OUTPUT_DEBUG)
        self.game.katrain.log(f"[TenukiStrategy] Previous move: {self.cn.move.gtp()}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[TenukiStrategy] Variance setting: {self.settings['stddev']}", OUTPUT_DEBUG)
        weighted_coords, ai_thoughts = generate_local_tenuki_weights(
            AI_TENUKI, 
            self.settings, 
            policy_grid, 
            self.cn, 
            size
        )
        self.game.katrain.log(f"[TenukiStrategy] Generated {len(weighted_coords)} weighted coordinates", OUTPUT_DEBUG)
        if weighted_coords:
            top5 = heapq.nlargest(5, weighted_coords, key=lambda t: t[0] * t[1])
            self.game.katrain.log(f"[TenukiStrategy] Top 5 weighted coordinates (by policy*weight):", OUTPUT_DEBUG)
            for i, (pol, wt, x, y) in enumerate(top5):
                self.game.katrain.log(f"[TenukiStrategy] #{i+1}: ({x},{y}) - policy={pol:.2%}, weight={wt}, combined={pol*wt:.2%}", OUTPUT_DEBUG)
        return weighted_coords, ai_thoughts

@register_strategy(AI_FIGHTING)
class FightingStrategy(PickBasedStrategy):
    """Fighting strategy - weights moves toward unsettled areas near opponent stones"""

    def generate_move(self) -> Tuple[Move, str]:
        mode = self.settings.get("fighting_mode", "classic")
        self.game.katrain.log(f"[FightingStrategy] Mode: {mode}", OUTPUT_DEBUG)

        if self.settings.get("force_tengen_opening", False) and self.cn.next_player == "B" and len(self.game.stones) == 0:
            tx, ty = self.game.board_size[0] // 2, self.game.board_size[1] // 2
            self.game.katrain.log(f"[FightingStrategy] Force Tengen opening: playing B ({tx},{ty})", OUTPUT_DEBUG)
            return Move((tx, ty), player="B"), "Force Tengen opening."

        if mode == "scoreloss":
            return self._generate_scoreloss()
        elif mode == "human":
            return self._generate_human()
        elif mode == "complex":
            return self._generate_human(complex_mode=True)
        else:
            return self._generate_classic()

    def _generate_classic(self) -> Tuple[Move, str]:
        # Need at least a few opponent stones for fighting weights to be meaningful
        opponent_stones = [s for s in self.game.stones if s.player != self.cn.next_player]
        if len(opponent_stones) < 2:
            self.game.katrain.log(
                f"[FightingStrategy] Too few opponent stones ({len(opponent_stones)}), falling back to WeightedStrategy",
                OUTPUT_DEBUG,
            )
            return WeightedStrategy(self.game, {
                "pick_override": 0.9,
                "weaken_fac": 1,
                "lower_bound": 0.02,
            }).generate_move()
        return super().generate_move()

    def _build_fighting_weight_dict(self):
        """力戦重みの辞書 {(x,y): weight} を返す"""
        size = self.game.board_size
        ownership_grid = var_to_grid(self.cn.ownership, size) if self.cn.ownership else None
        opponent_coords = [s.coords for s in self.game.stones if s.player != self.cn.next_player]
        unsettled_power = self.settings.get("unsettled_power", 2.0)
        prox_var = self.settings.get("proximity_stddev", 3.0) ** 2
        
        invasion_bonus = self.settings.get("fighting_invasion_bonus", 1.0)
        contact_boost = self.settings.get("fighting_contact_boost", 1.0)
        player_sign = 1 if self.cn.next_player == "B" else -1
        
        weights = {}
        for x in range(size[0]):
            for y in range(size[1]):
                o = ownership_grid[y][x] if ownership_grid else 0.0
                unsettled = (1.0 - abs(o)) ** unsettled_power
                
                min_dist_sq = 1000
                if opponent_coords:
                    min_dist_sq = min((x - ox) ** 2 + (y - oy) ** 2 for ox, oy in opponent_coords)
                    prox = math.exp(-0.5 * min_dist_sq / prox_var)
                else:
                    prox = 1.0
                
                w = unsettled * prox
                
                if min_dist_sq == 1:
                    w *= contact_boost
                    
                if (player_sign * o) < -0.5 and min_dist_sq <= 2:
                    w *= invasion_bonus
                    
                weights[(x, y)] = max(w, 1e-6)
        return weights

    def _build_complexity_weight_dict(self):
        """複雑化重み = 力戦重み（contact/invasion 込み）× 切りボーナス。"""
        base_weights = self._build_fighting_weight_dict()
        cut_boost = self.settings.get("complexity_cut_boost", 2.0)
        opponent_player = "W" if self.cn.next_player == "B" else "B"
        return _apply_cut_boost(
            base_weights, self.game.board, self.game.chains, opponent_player, cut_boost
        )

    def _generate_scoreloss(self) -> Tuple[Move, str]:
        """案A: ScoreLoss系フィルタ + 力戦重みで着手選択"""
        self.game.katrain.log(f"[FightingStrategy:scoreloss] Starting move generation", OUTPUT_DEBUG)
        self.wait_for_analysis()

        candidate_moves = self.cn.candidate_moves
        if not candidate_moves:
            self.game.katrain.log(f"[FightingStrategy:scoreloss] No candidate moves, passing", OUTPUT_DEBUG)
            return Move(None, player=self.cn.next_player), "No candidate moves found, passing."

        # パスが最善なら強制パス
        top_cand = Move.from_gtp(candidate_moves[0]["move"], player=self.cn.next_player)
        if top_cand.is_pass:
            self.game.katrain.log(f"[FightingStrategy:scoreloss] Top move is pass, forcing pass", OUTPUT_DEBUG)
            return top_cand, "Top move is pass, forcing pass."

        # 損失フィルタ
        fighting_max_loss = self.settings.get("fighting_max_loss", 3.0)
        good_moves = [d for d in candidate_moves if d["pointsLost"] < fighting_max_loss and not Move.from_gtp(d["move"], player=self.cn.next_player).is_pass]
        self.game.katrain.log(
            f"[FightingStrategy:scoreloss] {len(good_moves)}/{len(candidate_moves)} moves pass loss filter (max_loss={fighting_max_loss})",
            OUTPUT_DEBUG,
        )

        if not good_moves:
            self.game.katrain.log(f"[FightingStrategy:scoreloss] No moves pass filter, using best move", OUTPUT_DEBUG)
            return top_cand, "All moves exceed loss threshold, playing best move."

        # 力戦重み
        opponent_stones = [s for s in self.game.stones if s.player != self.cn.next_player]
        if len(opponent_stones) >= 2:
            fighting_weights = self._build_fighting_weight_dict()
        else:
            fighting_weights = {}

        # 損失重み × 力戦重み
        weighted_moves = []
        for d in good_moves:
            move = Move.from_gtp(d["move"], player=self.cn.next_player)
            points_lost = d["pointsLost"]
            score_weight = math.exp(min(200, -5 * max(0, points_lost)))
            fight_weight = fighting_weights.get(move.coords, 1e-6) if move.coords and fighting_weights else 1.0
            combined = score_weight * fight_weight
            weighted_moves.append((points_lost, combined, move))

        # デバッグ: 上位5手表示
        top5 = heapq.nlargest(5, weighted_moves, key=lambda t: t[1])
        self.game.katrain.log(f"[FightingStrategy:scoreloss] Top 5 weighted moves:", OUTPUT_DEBUG)
        for i, (pl, w, m) in enumerate(top5):
            self.game.katrain.log(f"  #{i+1}: {m.gtp()} loss={pl:.2f} weight={w:.4f}", OUTPUT_DEBUG)

        # 重み付き選択
        selected = weighted_selection_without_replacement(weighted_moves, 1)[0]
        aimove = selected[2]
        ai_thoughts = (
            f"ScoreLoss+Fighting: {len(good_moves)} moves within {fighting_max_loss}pt loss. "
            f"Selected {aimove.gtp()} (loss={selected[0]:.1f}, weight={selected[1]:.3f})."
        )
        self.game.katrain.log(f"[FightingStrategy:scoreloss] Selected: {aimove.gtp()}", OUTPUT_DEBUG)
        return aimove, ai_thoughts

    def _generate_human(self, complex_mode: bool = False) -> Tuple[Move, str]:
        """案B: HumanStyleStrategy拡張 + 力戦重みで着���選択"""
        self.game.katrain.log(
            f"[FightingStrategy:{'complex' if complex_mode else 'human'}] Starting move generation",
            OUTPUT_DEBUG,
        )

        # complex モード用の変数を早期初期化（move_infos が空でも Step 4/5 で参照されるため）
        complexity_weights = {}
        current_lead = 0.0

        # 標準解析を待つ（ownership取得のため）
        self.wait_for_analysis()

        # --- Stage 1: humanSLProfile付きクエリ（9段固定） ---
        human_profile = "rank_9d"
        override_settings = {
            "humanSLProfile": human_profile,
            "ignorePreRootHistory": False,
        }
        self.game.katrain.log(f"[FightingStrategy:human] Stage 1: requesting humanSL analysis ({human_profile})", OUTPUT_DEBUG)

        analysis = None
        error = False

        def set_analysis(a, partial_result):
            nonlocal analysis
            if not partial_result:
                analysis = a

        def set_error(a):
            nonlocal error
            error = True
            self.game.katrain.log(f"[FightingStrategy:human] Error in Stage 1: {a}", OUTPUT_ERROR)

        engine = self.game.engines[self.cn.player]
        engine.request_analysis(
            self.cn,
            callback=set_analysis,
            error_callback=set_error,
            priority=PRIORITY_EXTRA_AI_QUERY,
            include_policy=True,
            extra_settings=override_settings,
        )

        while not (error or analysis):
            self.raise_if_discarded()
            time.sleep(0.01)
            engine.check_alive(exception_if_dead=True)

        if error or not analysis or "humanPolicy" not in analysis:
            self.game.katrain.log(f"[FightingStrategy:human] Stage 1 failed, falling back to scoreloss mode", OUTPUT_DEBUG)
            return self._generate_scoreloss()

        board_size = self.game.board_size
        human_policy = analysis["humanPolicy"]

        # --- Stage 2: クリーンクエリ（正確なスコア取得） ---
        clean_override_settings = {
            "ignorePreRootHistory": False,
            "wideRootNoise": 0.0,
        }
        clean_analysis = None
        clean_error = False

        def set_clean_analysis(a, partial_result):
            nonlocal clean_analysis
            if not partial_result:
                clean_analysis = a

        def set_clean_error(a):
            nonlocal clean_error
            clean_error = True
            self.game.katrain.log(f"[FightingStrategy:human] Error in Stage 2: {a}", OUTPUT_ERROR)

        self.game.katrain.log(f"[FightingStrategy:human] Stage 2: requesting clean analysis", OUTPUT_DEBUG)
        engine.request_analysis(
            self.cn,
            callback=set_clean_analysis,
            error_callback=set_clean_error,
            priority=PRIORITY_EXTRA_AI_QUERY,
            include_policy=False,
            extra_settings=clean_override_settings,
        )

        while not (clean_error or clean_analysis):
            self.raise_if_discarded()
            time.sleep(0.01)
            engine.check_alive(exception_if_dead=True)

        # --- 悪手フィ��タ ---
        bx, by = board_size
        current_move = self.cn.depth
        BAD_MOVE_THRESHOLD, _COMPLEXITY_BASE_CAP, _COMPLEXITY_MAX_CAP = _fighting_loss_thresholds(
            self.settings, board_size, current_move
        )
        self.game.katrain.log(
            f"[FightingStrategy:human] Loss thresholds: board={bx}x{by} move={current_move} "
            f"bad_move={BAD_MOVE_THRESHOLD} complexity_base={_COMPLEXITY_BASE_CAP} "
            f"complexity_max={_COMPLEXITY_MAX_CAP}",
            OUTPUT_DEBUG,
        )

        if clean_analysis and not clean_error:
            move_infos = clean_analysis.get("moveInfos", [])
            self.game.katrain.log(f"[FightingStrategy:human] Using clean moveInfos ({len(move_infos)} moves)", OUTPUT_DEBUG)
        else:
            move_infos = analysis.get("moveInfos", [])
            self.game.katrain.log(f"[FightingStrategy:human] Clean query failed, using biased moveInfos", OUTPUT_DEBUG)

        # area scoringルール判定（中国・AGA・Tromp-Taylor・NZ・石計算）
        _ruleset = self.cn.ruleset
        _rules = KataGoEngine.get_rules(_ruleset)
        is_area_scoring = (
            (isinstance(_rules, str) and _rules.lower() in ["chinese", "aga", "tromp-taylor", "new zealand", "stone_scoring"])
            or (isinstance(_rules, dict) and _rules.get("scoring", "").lower() == "area")
        )

        good_moves = set()
        best_gtp_by_score = None
        if move_infos:
            player_sign = 1 if self.cn.next_player == "B" else -1
            best_score = max(mi.get("scoreLead", 0) * player_sign for mi in move_infos) / player_sign
            best_gtp_by_score = max(
                move_infos, key=lambda mi: mi.get("scoreLead", 0) * player_sign
            ).get("move", "")

            if best_gtp_by_score == "pass":
                self.game.katrain.log(f"[FightingStrategy:human] Best move is pass, forcing pass", OUTPUT_DEBUG)
                return Move(None, player=self.cn.next_player), "Best move is pass, forcing pass."

            self.game.katrain.log(
                f"[FightingStrategy:human] Move {current_move}: threshold={BAD_MOVE_THRESHOLD}, best_score={best_score:.1f}",
                OUTPUT_DEBUG,
            )
            
            chaos_relax = self.settings.get("fighting_chaos_relax", 0.0)
            ownership_grid = var_to_grid(self.cn.ownership, board_size) if self.cn.ownership else None
            opponent_coords = [s.coords for s in self.game.stones if s.player != self.cn.next_player]

            def _filter_moves(move_infos, threshold_base, chaos_relax, ownership_grid, opponent_coords, player_sign, best_score):
                """指定閾値で悪手フィルタを実行し、通過した手のsetを返す。"""
                result = set()
                for mi in move_infos:
                    gtp_move = mi.get("move", "")
                    score = mi.get("scoreLead", 0)
                    loss = player_sign * (best_score - score)

                    threshold = threshold_base
                    if chaos_relax > 0.0 and gtp_move != "pass":
                        mx, my = Move.from_gtp(gtp_move, player=self.cn.next_player).coords
                        o = ownership_grid[my][mx] if ownership_grid else 0.0
                        is_opponent_terr = (player_sign * o) < -0.5

                        min_dist_sq = 1000
                        if opponent_coords:
                            min_dist_sq = min((mx - ox) ** 2 + (my - oy) ** 2 for ox, oy in opponent_coords)

                        if is_opponent_terr and min_dist_sq == 1:
                            threshold += chaos_relax

                    if loss < threshold:
                        result.add(gtp_move)
                return result

            # --- complex モード: リード適応＋鋭さ＋複雑さゲート ---
            # complexity_weights: cut_boost 込み（最終選択の重み付け用）
            # gate_weights: cut_boost 抜きの素の力戦重み（損失予算ゲートの複雑さ条件用）。
            #   cut_boost で max が膨らみ高損失手が閾値(0.5×max)を超えられず門前払いになる
            #   相互干渉を避けるため、ゲート判定は素の力戦重みで行う。
            complexity_weights = {}
            gate_weights = {}
            current_lead = best_score
            if complex_mode:
                _opp_stones = [s for s in self.game.stones if s.player != self.cn.next_player]
                if len(_opp_stones) >= 2:
                    complexity_weights = self._build_complexity_weight_dict()
                    gate_weights = self._build_fighting_weight_dict()
                root_src = clean_analysis if (clean_analysis and not clean_error) else analysis
                current_lead = player_sign * (root_src or {}).get("rootInfo", {}).get("scoreLead", best_score)
                lead_threshold = self.settings.get("complexity_lead_threshold", 15.0)
                complexity_max_loss = _COMPLEXITY_MAX_CAP
                sharpness_min = self.settings.get("complexity_sharpness_min", 3.0)
                complexity_base_max_loss = _COMPLEXITY_BASE_CAP
                complexity_weight_by_gtp = {
                    Move((x, y), player=self.cn.next_player).gtp(): w
                    for (x, y), w in gate_weights.items()
                }
                good_moves = _complexity_loss_filter(
                    move_infos, best_score, player_sign, BAD_MOVE_THRESHOLD,
                    current_lead, lead_threshold, complexity_max_loss, sharpness_min,
                    _COMPLEXITY_WEIGHT_FRAC, complexity_weight_by_gtp, _COMPLEXITY_RAMP,
                    complexity_base_max_loss,
                )
                _effective_cap = max(
                    _complexity_relaxed_cap(current_lead, BAD_MOVE_THRESHOLD, lead_threshold, complexity_max_loss),
                    complexity_base_max_loss,
                )
                self.game.katrain.log(
                    f"[FightingStrategy:complex] lead={current_lead:.1f} "
                    f"cap={_effective_cap:.1f} (base={complexity_base_max_loss:.1f}) "
                    f"{len(good_moves)} moves pass complexity filter",
                    OUTPUT_DEBUG,
                )
            else:
                good_moves = _filter_moves(move_infos, BAD_MOVE_THRESHOLD, chaos_relax, ownership_grid, opponent_coords, player_sign, best_score)
            # --- 段階的閾値緩和フェイルセーフ ---
            _FILTER_RELAXATION_STEPS = [1.5, 2.0]
            _FILTER_ABSOLUTE_CAP = 9.0
            if not complex_mode and not good_moves:
                original_threshold = BAD_MOVE_THRESHOLD
                for multiplier in _FILTER_RELAXATION_STEPS:
                    relaxed_threshold = original_threshold * multiplier
                    good_moves = _filter_moves(move_infos, relaxed_threshold, chaos_relax, ownership_grid, opponent_coords, player_sign, best_score)
                    if good_moves:
                        self.game.katrain.log(
                            f"[FightingStrategy:human] Filter relaxed: threshold {original_threshold} -> {relaxed_threshold:.1f}, found {len(good_moves)} moves",
                            OUTPUT_DEBUG,
                        )
                        break
                if not good_moves:
                    good_moves = _filter_moves(move_infos, _FILTER_ABSOLUTE_CAP, 0.0, ownership_grid, opponent_coords, player_sign, best_score)
                    if good_moves:
                        self.game.katrain.log(
                            f"[FightingStrategy:human] Filter relaxed: threshold {original_threshold} -> {_FILTER_ABSOLUTE_CAP} (absolute cap), found {len(good_moves)} moves",
                            OUTPUT_DEBUG,
                        )
                if not good_moves and best_gtp_by_score:
                    self.game.katrain.log(
                        f"[FightingStrategy:human] Filter failsafe: no moves passed even at {_FILTER_ABSOLUTE_CAP}pt cap, forcing best-score move {best_gtp_by_score}",
                        OUTPUT_DEBUG,
                    )
                    if best_gtp_by_score == "pass":
                        return Move(None, player=self.cn.next_player), "Filter failsafe: best move is pass."
                    return Move.from_gtp(best_gtp_by_score, player=self.cn.next_player), (
                        f"Filter failsafe: no moves within {_FILTER_ABSOLUTE_CAP}pt, forced {best_gtp_by_score}."
                    )
            if not complex_mode:
                self.game.katrain.log(
                    f"[FightingStrategy:human] {len(good_moves)} moves pass score filter",
                    OUTPUT_DEBUG,
                )

            # --- 安全弁クロスバリデーション用ヘルパー ---
            def _safety_valve_cross_check(forced_gtp, candidate_gtp, p_sign, label="v1"):
                """安全弁の強制手をRegular分析でクロスチェック。安全ならTrue。"""
                _CROSS_CHECK_MAX_LOSS = 2.0
                _reg_moves = self.cn.analysis.get("moves", {})
                _reg_forced = _reg_moves.get(forced_gtp)
                _reg_candidate = _reg_moves.get(candidate_gtp)
                if _reg_forced is None:
                    self.game.katrain.log(
                        f"[FightingStrategy:human] Safety {label}: {forced_gtp} not in regular analysis, skipping force",
                        OUTPUT_DEBUG,
                    )
                    return False
                if _reg_candidate is None:
                    return True
                reg_forced_score = _reg_forced.get("scoreLead", 0)
                reg_cand_score = _reg_candidate.get("scoreLead", 0)
                reg_loss = p_sign * (reg_cand_score - reg_forced_score)
                if reg_loss > _CROSS_CHECK_MAX_LOSS:
                    self.game.katrain.log(
                        f"[FightingStrategy:human] Safety {label} cross-check FAILED: "
                        f"{forced_gtp} loses {reg_loss:.2f}pt vs {candidate_gtp} in regular analysis",
                        OUTPUT_DEBUG,
                    )
                    return False
                return True

            # 安全弁: 最多探索手のlossが閾値以上なら最善スコア手を確定選択（力戦特性を無視）
            _SAFETY_LOSS_THRESHOLD = 4.0
            if complex_mode:
                _SAFETY_LOSS_THRESHOLD = max(
                    4.0,
                    _complexity_relaxed_cap(
                        current_lead, BAD_MOVE_THRESHOLD, lead_threshold, complexity_max_loss,
                    ),
                    complexity_base_max_loss,
                )
            max_visit_mi = max(move_infos, key=lambda mi: mi.get("visits", 0))
            max_visit_gtp = max_visit_mi.get("move", "")
            max_visit_score = max_visit_mi.get("scoreLead", 0)
            max_visit_loss = player_sign * (best_score - max_visit_score)
            if max_visit_loss >= _SAFETY_LOSS_THRESHOLD and best_gtp_by_score and best_gtp_by_score != max_visit_gtp:
                if _safety_valve_cross_check(best_gtp_by_score, max_visit_gtp, player_sign, "v1"):
                    self.game.katrain.log(
                        f"[FightingStrategy:human] Safety valve: max-visit move {max_visit_gtp} "
                        f"loss={max_visit_loss:.2f} >= {_SAFETY_LOSS_THRESHOLD}, "
                        f"forcing best-score move {best_gtp_by_score}",
                        OUTPUT_DEBUG,
                    )
                    if best_gtp_by_score == "pass":
                        return Move(None, player=self.cn.next_player), "Safety valve: best move is pass."
                    return Move.from_gtp(best_gtp_by_score, player=self.cn.next_player), (
                        f"Safety valve: max-visit {max_visit_gtp} had loss={max_visit_loss:.2f}, "
                        f"forced best-score move {best_gtp_by_score}."
                    )

        # --- humanPolicy × fighting_weight で候補構築 ---
        opponent_stones = [s for s in self.game.stones if s.player != self.cn.next_player]
        if complex_mode:
            fighting_weights = complexity_weights
        elif len(opponent_stones) >= 2:
            fighting_weights = self._build_fighting_weight_dict()
        else:
            fighting_weights = {}

        moves = []
        filtered_count = 0
        has_filter = len(good_moves) > 0
        for x in range(board_size[0]):
            for y in range(board_size[1]):
                idx = (board_size[1] - y - 1) * board_size[0] + x
                if idx < len(human_policy) and human_policy[idx] > 0:
                    m = Move((x, y), player=self.cn.next_player)
                    if has_filter and m.gtp() not in good_moves:
                        filtered_count += 1
                    else:
                        hp_weight = human_policy[idx]
                        fight_weight = fighting_weights.get((x, y), 1e-6) if fighting_weights else 1.0
                        combined = hp_weight * fight_weight
                        moves.append((m, combined))

        # Add pass move if it has positive probability and is acceptable
        if len(human_policy) > board_size[0] * board_size[1] and human_policy[-1] > 0:
            if not has_filter or "pass" in good_moves:
                moves.append((Move(None, player=self.cn.next_player), human_policy[-1]))

        self.game.katrain.log(
            f"[FightingStrategy:human] {len(moves)} candidate moves ({filtered_count} filtered)",
            OUTPUT_DEBUG,
        )

        # 安全弁v2: 最高重み候補のlossが閾値以上なら最善スコア手を確定選択
        # 安全弁v1はmove_infosの最多探索手を対象とするが、実際に選ばれる手は
        # humanPolicy×fighting_weightで決まるため、v2でその手を直接チェックする
        if moves and move_infos and best_gtp_by_score:
            _score_by_gtp_v2 = {mi.get("move", ""): mi.get("scoreLead", 0) for mi in move_infos}
            top_move_v2, _ = max(moves, key=lambda x: x[1])
            top_gtp_v2 = top_move_v2.gtp()
            if top_gtp_v2 in _score_by_gtp_v2 and top_gtp_v2 != best_gtp_by_score:
                top_loss_v2 = player_sign * (best_score - _score_by_gtp_v2[top_gtp_v2])
                self.game.katrain.log(
                    f"[FightingStrategy:human] Safety v2: top weighted move {top_gtp_v2} loss={top_loss_v2:.2f}",
                    OUTPUT_DEBUG,
                )
                if top_loss_v2 >= _SAFETY_LOSS_THRESHOLD:
                    if _safety_valve_cross_check(best_gtp_by_score, top_gtp_v2, player_sign, "v2"):
                        self.game.katrain.log(
                            f"[FightingStrategy:human] Safety valve v2: top weighted {top_gtp_v2} "
                            f"loss={top_loss_v2:.2f} >= {_SAFETY_LOSS_THRESHOLD}, "
                            f"forcing best-score move {best_gtp_by_score}",
                            OUTPUT_DEBUG,
                        )
                        if best_gtp_by_score == "pass":
                            return Move(None, player=self.cn.next_player), "Safety valve v2: best move is pass."
                        return Move.from_gtp(best_gtp_by_score, player=self.cn.next_player), (
                            f"Safety valve v2: top weighted {top_gtp_v2} had loss={top_loss_v2:.2f}, "
                            f"forced best-score move {best_gtp_by_score}."
                        )

        # 全手フィルタ時のフォールバック
        if not moves:
            self.game.katrain.log(f"[FightingStrategy:human] All moves filtered, using best search move", OUTPUT_DEBUG)
            if move_infos:
                if (bx == 9 and by == 9 or bx == 13 and by == 13) and best_gtp_by_score:
                    best_gtp = best_gtp_by_score
                else:
                    best_gtp = move_infos[0].get("move", "pass")
                if best_gtp == "pass":
                    return Move(None, player=self.cn.next_player), "All human moves filtered, playing best move."
                else:
                    coords = Move.from_gtp(best_gtp, player=self.cn.next_player)
                    return coords, "All human moves filtered, playing best move."
            return Move(None, player=self.cn.next_player), "No valid moves found."

        # passが候補手に含まれているかチェック
        if any(m.is_pass for m, _ in moves):
            if is_area_scoring:
                # area scoring（中国ルール等）ではダメ詰めが score-neutral なので、
                # 目数だけではパスの可否を決められない（_area_scoring_should_pass 参照）。
                # best_gtp_by_score == "pass" は既に上で処理済み
                pass_mi = next((mi for mi in (move_infos or []) if mi.get("move") == "pass"), None)
                pass_loss = None
                if pass_mi is not None:
                    pass_loss = player_sign * (best_score - pass_mi.get("scoreLead", best_score))
                if _area_scoring_should_pass(moves, pass_loss):
                    self.game.katrain.log(
                        f"[FightingStrategy:human] Area scoring: pass is top human move "
                        f"(loss={pass_loss:.2f}), forcing pass", OUTPUT_DEBUG
                    )
                    return Move(None, player=self.cn.next_player), "Area scoring: pass near-optimal, forcing pass."
                moves_without_pass = [(m, w) for m, w in moves if not m.is_pass]
                if moves_without_pass:
                    moves = moves_without_pass
                    self.game.katrain.log(
                        f"[FightingStrategy:human] Area scoring: pass removed from candidates "
                        f"(better non-pass moves exist, best={best_gtp_by_score})", OUTPUT_DEBUG
                    )
                    # fall through to normal selection
                else:
                    if best_gtp_by_score and best_gtp_by_score != "pass":
                        return Move.from_gtp(best_gtp_by_score, player=self.cn.next_player), \
                            "Area scoring: playing best non-pass move."
                    return Move(None, player=self.cn.next_player), "Area scoring: no non-pass candidates."
            else:
                self.game.katrain.log(f"[FightingStrategy:human] Pass is among candidates, forcing pass", OUTPUT_DEBUG)
                return Move(None, player=self.cn.next_player), "Pass is in candidates, forcing pass."

        # 終局時: humanPolicy最上位手（力戦重み無視）
        endgame_threshold = 32 if (bx == 9 and by == 9) else math.ceil(bx * by * 0.5)
        if current_move >= endgame_threshold:
            # 終局は力戦重みなしのhumanPolicyで選択
            endgame_moves = []
            for x in range(board_size[0]):
                for y in range(board_size[1]):
                    idx = (board_size[1] - y - 1) * board_size[0] + x
                    if idx < len(human_policy) and human_policy[idx] > 0:
                        m = Move((x, y), player=self.cn.next_player)
                        if not has_filter or m.gtp() in good_moves:
                            endgame_moves.append((m, human_policy[idx]))
            if endgame_moves:
                top_move = max(endgame_moves, key=lambda x: x[1])
                self.game.katrain.log(
                    f"[FightingStrategy:human] Endgame: playing top humanPolicy move {top_move[0].gtp()}",
                    OUTPUT_DEBUG,
                )
                return top_move[0], f"Endgame: played top humanPolicy move {top_move[0].gtp()}."

        # complex: 予算バンド（loss>=base_threshold、既にsharp+complexゲート通過済み）の勝負手を
        # 選択でも実際に打てるよう重みを底上げする。humanPolicy≒0で抽選に勝てない問題への対処。
        # ゲートが品質を担保しているので「ただの悪手」は混ざらない。
        if complex_mode and moves and _COMPLEXITY_SACRIFICE_FLOOR > 0:
            loss_by_gtp = {
                mi.get("move", ""): player_sign * (best_score - mi.get("scoreLead", 0))
                for mi in (move_infos or [])
            }
            # ゲート通過済みだが humanPolicy=0 で選択プールに入らなかった予算バンド手を追加
            _present = {m.gtp() for m, _ in moves}
            for _gtp in good_moves:
                if _gtp != "pass" and _gtp not in _present and loss_by_gtp.get(_gtp, 0.0) >= BAD_MOVE_THRESHOLD:
                    _bm = Move.from_gtp(_gtp, player=self.cn.next_player)
                    if _bm.coords is not None:
                        moves.append((_bm, 0.0))
            _losses = [loss_by_gtp.get(m.gtp(), 0.0) for m, _ in moves]
            _floored = _floor_budget_weights(
                [w for _, w in moves], _losses, BAD_MOVE_THRESHOLD, _COMPLEXITY_SACRIFICE_FLOOR
            )
            _n_budget = sum(1 for lv in _losses if lv >= BAD_MOVE_THRESHOLD)
            if _n_budget:
                moves = [(m, _floored[i]) for i, (m, _) in enumerate(moves)]
                self.game.katrain.log(
                    f"[FightingStrategy:complex] Sacrifice floor: {_n_budget} budget moves "
                    f"(loss>={BAD_MOVE_THRESHOLD}) floored to {_COMPLEXITY_SACRIFICE_FLOOR}x max weight",
                    OUTPUT_DEBUG,
                )

        # デバッグ: 上位5手表示
        top5 = sorted(moves, key=lambda x: -x[1])[:5]
        top_str = "\n".join([f"#{i+1}: {m.gtp()} weight={w:.4f}" for i, (m, w) in enumerate(top5)])
        self.game.katrain.log(f"[FightingStrategy:human] Top 5:\n{top_str}", OUTPUT_DEBUG)

        # 拮抗タイブレーク: 以下いずれかで発動 → スコア差2目以上なら高スコア手を確定選択
        # 1. humanPolicy比が5%以内（humanPolicy拮抗）
        # 2. Stage2 visitsがtop2 > top1 × 2.0（visits逆転: MCTSがhumanPolicy2位を実際には1位と判断）
        # 3. top2 visits ≥ top1 visits（visits同数・MCTSがtop1を優遇していない）
        _TIEBREAK_WEIGHT_RATIO = 1.05
        _TIEBREAK_VISITS_REVERSAL_RATIO = 2.0
        _TIEBREAK_SCORE_DIFF = 2.0
        if len(top5) >= 2 and move_infos:
            _player_sign = 1 if self.cn.next_player == "B" else -1
            _score_by_gtp = {mi.get("move", ""): mi.get("scoreLead", 0) * _player_sign for mi in move_infos}
            _visits_by_gtp = {mi.get("move", ""): mi.get("visits", 0) for mi in move_infos}
            top1_move, top1_w = top5[0]
            top2_move, top2_w = top5[1]
            top1_visits = _visits_by_gtp.get(top1_move.gtp(), 0)
            top2_visits = _visits_by_gtp.get(top2_move.gtp(), 0)
            is_policy_close = top2_w > 0 and top1_w / top2_w < _TIEBREAK_WEIGHT_RATIO
            is_visits_reversal = top2_visits > top1_visits * _TIEBREAK_VISITS_REVERSAL_RATIO
            is_mcts_nonprefer = top1_visits > 0 and top2_visits >= top1_visits
            if is_policy_close or is_visits_reversal or is_mcts_nonprefer:
                s1 = _score_by_gtp.get(top1_move.gtp())
                s2 = _score_by_gtp.get(top2_move.gtp())
                if s1 is not None and s2 is not None and abs(s1 - s2) >= _TIEBREAK_SCORE_DIFF:
                    winner = top1_move if s1 > s2 else top2_move
                    loser = top2_move if s1 > s2 else top1_move
                    trigger = "policy" if is_policy_close else ("visits_reversal" if is_visits_reversal else "mcts_nonprefer")
                    self.game.katrain.log(
                        f"[FightingStrategy:human] Tiebreak({trigger}): {winner.gtp()} over {loser.gtp()} "
                        f"(score diff={abs(s1-s2):.1f}pt, "
                        f"policy_ratio={top1_w/top2_w:.3f}, visits={top1_visits}/{top2_visits})",
                        OUTPUT_DEBUG,
                    )
                    return winner, (
                        f"\n{top_str}\n\nScore tiebreak({trigger}): played {winner.gtp()} "
                        f"(score diff={abs(s1-s2):.1f}pt). ({filtered_count} filtered)"
                    )

        # 重み付き選択
        selected = weighted_selection_without_replacement(moves, 1)[0]
        move = selected[0]
        self.game.katrain.log(f"[FightingStrategy:human] Selected: {move.gtp()}", OUTPUT_DEBUG)

        label = "Complex+Fighting" if complex_mode else "Human+Fighting"
        ai_thoughts = (
            f"\n{top_str}\n\n{label}: played {move.gtp()} "
            f"({filtered_count} bad moves filtered)"
        )
        return move, ai_thoughts

    def generate_weighted_coords(self, legal_policy_moves, policy_grid, size):
        self.game.katrain.log(f"[FightingStrategy] Generating fighting-based weights", OUTPUT_DEBUG)
        weighted_coords, ai_thoughts = generate_fighting_weights(
            self.settings, policy_grid, self.game, self.cn, size
        )
        self.game.katrain.log(
            f"[FightingStrategy] Generated {len(weighted_coords)} weighted coordinates",
            OUTPUT_DEBUG,
        )
        if weighted_coords:
            top5 = heapq.nlargest(5, weighted_coords, key=lambda t: t[0] * t[1])
            self.game.katrain.log(f"[FightingStrategy] Top 5 weighted coordinates (by policy*weight):", OUTPUT_DEBUG)
            for i, (pol, wt, x, y) in enumerate(top5):
                self.game.katrain.log(
                    f"[FightingStrategy] #{i+1}: ({x},{y}) - policy={pol:.2%}, weight={wt:.4f}, combined={pol*wt:.4f}",
                    OUTPUT_DEBUG,
                )
        return weighted_coords, ai_thoughts

_COMPLEXITY_WEIGHT_FRAC = 0.5
_COMPLEXITY_RAMP = 10.0
_COMPLEXITY_SACRIFICE_FLOOR = 0.3  # 予算バンド手の選択重みフロア（候補中最大重みに対する比、0で無効）


def _floor_budget_weights(weights, losses, base_threshold, floor_frac):
    """予算バンド（loss >= base_threshold）の手の選択重みを floor_frac × max(weights) まで
    底上げした新リストを返す。humanPolicy≒0 の勝負手が抽選で選ばれない問題への対処。
    floor_frac <= 0 で無効（現状維持）。"""
    if floor_frac <= 0 or not weights:
        return list(weights)
    floor_w = floor_frac * max(weights)
    return [max(w, floor_w) if losses[i] >= base_threshold else w for i, w in enumerate(weights)]


def _count_cut_adjacency(board, chains, coord, opponent_player):
    """coord (x,y) の4近傍に接する『異なる相手 chain』の数を返す。

    board: List[List[int]]  # board[y][x] = chain id（-1=空）
    chains: List[List[Move]]
    opponent_player: "B" or "W"
    戻り値が 2 以上なら『切り/楔』とみなせる。
    """
    x, y = coord
    height = len(board)
    width = len(board[0]) if height else 0
    opp_chain_ids = set()
    for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
        if 0 <= nx < width and 0 <= ny < height:
            c = board[ny][nx]
            if c >= 0 and chains[c] and chains[c][0].player == opponent_player:
                opp_chain_ids.add(c)
    return len(opp_chain_ids)


def _apply_cut_boost(weights, board, chains, opponent_player, cut_boost):
    """weights {(x,y): w} の空点かつ切り点に cut_boost を乗算した新 dict を返す。"""
    if cut_boost == 1.0:
        return dict(weights)
    boosted = {}
    for (x, y), w in weights.items():
        if board[y][x] == -1 and _count_cut_adjacency(board, chains, (x, y), opponent_player) >= 2:
            boosted[(x, y)] = w * cut_boost
        else:
            boosted[(x, y)] = w
    return boosted


def _complexity_relaxed_cap(current_lead, base_threshold, lead_threshold, max_loss, ramp=_COMPLEXITY_RAMP):
    """リードに応じた損失上限。current_lead < lead_threshold なら base のまま。"""
    if current_lead < lead_threshold or max_loss <= base_threshold:
        return base_threshold
    frac = min(1.0, (current_lead - lead_threshold) / ramp) if ramp > 0 else 1.0
    return base_threshold + frac * (max_loss - base_threshold)


def _passes_complexity_gate(loss, base_threshold, relaxed_cap, score_stdev, sharpness_min,
                            complexity_weight, max_complexity_weight, weight_frac):
    """1手がフィルタを通過するか判定する。"""
    if loss < base_threshold:
        return True
    if loss >= relaxed_cap:
        return False
    if score_stdev is None or score_stdev < sharpness_min:
        return False
    if max_complexity_weight <= 0:
        return False
    if complexity_weight < weight_frac * max_complexity_weight:
        return False
    return True


def _complexity_loss_filter(move_infos, best_score, player_sign, base_threshold,
                            current_lead, lead_threshold, max_loss, sharpness_min,
                            weight_frac, complexity_weight_by_gtp, ramp=_COMPLEXITY_RAMP,
                            base_max_loss=None):
    """complex モードの悪手フィルタ。通過手の GTP set を返す。

    base_max_loss: リードに関係なく常時開放するゲート付き帯の上限（None=base_threshold）。
    効く上限 = max(base_max_loss, リード適応 relaxed_cap)。無条件パス帯(loss<base_threshold)は不変。
    """
    relaxed_cap = _complexity_relaxed_cap(current_lead, base_threshold, lead_threshold, max_loss, ramp)
    if base_max_loss is not None:
        relaxed_cap = max(relaxed_cap, base_max_loss)
    max_cw = max(complexity_weight_by_gtp.values(), default=0.0)
    result = set()
    for mi in move_infos:
        gtp = mi.get("move", "")
        score = mi.get("scoreLead", 0)
        loss = player_sign * (best_score - score)
        stdev = mi.get("scoreStdev")
        cw = complexity_weight_by_gtp.get(gtp, 0.0)
        if _passes_complexity_gate(loss, base_threshold, relaxed_cap, stdev, sharpness_min, cw, max_cw, weight_frac):
            result.add(gtp)
    return result


_FIGHTING_LOSS_DEFAULTS = {
    # 盤面クラス: (序盤閾値, 中盤以降閾値, complexity base 上限, complexity max 上限)
    "9": (0.5, 3.3, 3.3, 6.0),
    "std": (2.8, 5.6, 5.6, 10.0),
}


def _fighting_loss_thresholds(settings, board_size, current_move):
    """力戦派 human/complex の損失閾値を盤面サイズ×フェーズで解決する。

    settings: ai:p:fighting の設定 dict
    board_size: (bx, by)
    current_move: 現在の手数（0 始まり）

    戻り値: (bad_move_threshold, complexity_base_max_loss, complexity_max_loss)

    bad_move_threshold は序盤/中盤以降で切り替わる。complexity の2上限はフェーズ
    非依存で、盤面サイズだけで決まる。9路と 13/19路は完全に独立したキーを使うので
    片方の設定がもう片方へ漏れない。
    """
    bx, by = board_size
    if bx == 9 and by == 9:
        suffix = "_9"
        opening_default, normal_default, base_default, max_default = _FIGHTING_LOSS_DEFAULTS["9"]
    else:
        suffix = ""
        opening_default, normal_default, base_default, max_default = _FIGHTING_LOSS_DEFAULTS["std"]

    opening_boundary = math.ceil(0.14 * bx * by)
    if current_move < opening_boundary:
        bad_move_threshold = settings.get(f"fighting_human_opening_max_loss{suffix}", opening_default)
    else:
        bad_move_threshold = settings.get(f"fighting_human_max_loss{suffix}", normal_default)

    return (
        bad_move_threshold,
        settings.get(f"complexity_base_max_loss{suffix}", base_default),
        settings.get(f"complexity_max_loss{suffix}", max_default),
    )


def _get_corner_star_points(board_size):
    """盤面サイズに応じた隅の星点（4-4点相当）の集合を返す"""
    bx, by = board_size
    near_x = 3 if bx >= 13 else min(2, bx - 1)
    near_y = 3 if by >= 13 else min(2, by - 1)
    far_x = bx - 1 - near_x
    far_y = by - 1 - near_y
    return {(near_x, near_y), (far_x, near_y), (near_x, far_y), (far_x, far_y)}


def _diagonal_star(corner, corner_stars):
    """4隅星点の中から、指定した隅の対角線上にある星点を返す（両座標が異なる点）"""
    for c in corner_stars:
        if c[0] != corner[0] and c[1] != corner[1]:
            return c
    return None


def _get_star_lines(board_size):
    """19路盤の4辺それぞれの星点ライン（隅2 + 中辺星1 の3点コリニア集合）を返す。

    中辺の星が存在しない盤面（13/9路等）では空リストを返す（= n=3 三連星は19路専用）。
    """
    bx, by = board_size
    if not (bx == 19 and by == 19):
        return []
    near_x, far_x = 3, bx - 4   # 3, 15
    near_y, far_y = 3, by - 4   # 3, 15
    mid_x, mid_y = bx // 2, by // 2  # 9, 9
    bottom = [(near_x, near_y), (mid_x, near_y), (far_x, near_y)]
    top    = [(near_x, far_y),  (mid_x, far_y),  (far_x, far_y)]
    left   = [(near_x, near_y), (near_x, mid_y), (near_x, far_y)]
    right  = [(far_x, near_y),  (far_x, mid_y),  (far_x, far_y)]
    return [bottom, top, left, right]


def _compute_star_opening_targets(board_size, stones, ai_player, n):
    """星打ち布石で次に打つべき星点座標の集合を返す。

    n=2: 隅4星のみを使う2連星ロジック（HumanStyle 既存挙動の移植）。
    n=3: 側辺ライン（隅2+中辺星）を使う三連星ロジック（19路専用）。
    強制不要・完成済み・盤面非対応なら空集合を返す。
    """
    opp = "W" if ai_player == "B" else "B"
    stones_by_pos = {m.coords: m.player for m in stones if m.coords is not None}
    corner_stars = _get_corner_star_points(board_size)

    if n == 2:
        ai_stars = [c for c in corner_stars if stones_by_pos.get(c) == ai_player]
        opp_stars = [c for c in corner_stars if stones_by_pos.get(c) == opp]
        empty = {c for c in corner_stars if c not in stones_by_pos}
        if len(ai_stars) == 0 and empty:
            if opp_stars:
                diag = _diagonal_star(opp_stars[0], corner_stars)
                return {diag} if diag and diag in empty else set(empty)
            return set(empty)
        if len(ai_stars) == 1 and empty:
            first = ai_stars[0]
            same_side = {c for c in corner_stars if c[0] == first[0] or c[1] == first[1]} - {first}
            return same_side & empty
        return set()

    if n == 3:
        lines = _get_star_lines(board_size)
        if not lines:
            return set()
        # 各ラインの AI石数・相手石数・空点を集計
        line_stats = []  # (ai_count, opp_count, empty_points)
        for line in lines:
            ai_count = sum(1 for p in line if stones_by_pos.get(p) == ai_player)
            opp_count = sum(1 for p in line if stones_by_pos.get(p) == opp)
            empty_pts = {p for p in line if p not in stones_by_pos}
            line_stats.append((ai_count, opp_count, empty_pts))
        # いずれかのラインが既に完成していれば強制終了
        if any(ai_count >= 3 for ai_count, _, _ in line_stats):
            return set()
        max_ai = max(ai_count for ai_count, _, _ in line_stats)
        if max_ai == 0:
            # AI 石ゼロ（初手）→ 相手石が無いラインの空き隅星から開始（中辺星は最初に出さない）
            starts = set()
            for ai_count, opp_count, empty_pts in line_stats:
                if opp_count == 0:
                    starts |= {p for p in empty_pts if p in corner_stars}
            return starts
        # AI が最も石を置いた「コミット済みライン」のみを対象にする。
        # コミット済みラインが相手に妨害されていなければ、その空点で続行（完成を目指す）。
        committed_viable = [
            empty_pts for ai_count, opp_count, empty_pts in line_stats
            if ai_count == max_ai and opp_count == 0
        ]
        if committed_viable:
            targets = set()
            for empty_pts in committed_viable:
                targets |= empty_pts
            return targets
        # コミット済みラインがすべて相手に妨害された → 三連星は崩れたとみなし強制終了。
        # （別ラインへ pivot せず通常 jigo に戻す）
        return set()

    return set()


def _select_star_target(target_stars, human_policy, board_size):
    """target_stars の中から humanPolicy 最大の座標を返す。同値は座標昇順で決定的に選ぶ。

    humanPolicy が全て 0（modern_style で星点に 0 が返るケース）でも強制するため、
    hp による足切りは行わず最小座標を返す。
    """
    bx, by = board_size

    def hp(coord):
        x, y = coord
        idx = (by - y - 1) * bx + x
        return human_policy[idx] if 0 <= idx < len(human_policy) else 0.0

    # 座標昇順で走査し max を取る → 同値時は最小座標が選ばれる（決定的）
    return max(sorted(target_stars), key=hp)


@register_strategy(AI_HUMAN)
@register_strategy(AI_PRO)
class HumanStyleStrategy(AIStrategy):
    """Strategy that imitates human play at various skill levels"""

    # (Stage1, Stage2) の探索数。None＝どちらも config の max_visits（従来）。難解＋19路の「序盤を速く打つ」だけが入れる
    stage_visits = None
    
    def __init__(self, game: Game, ai_settings: Dict):
        super().__init__(game, ai_settings)
        self.game.katrain.log(f"[HumanStyleStrategy] Initializing HumanStyleStrategy", OUTPUT_DEBUG)
        self.game.katrain.log(f"[HumanStyleStrategy] AI settings: {ai_settings}", OUTPUT_DEBUG)
        
    def generate_move(self) -> Tuple[Move, str]:
        self.game.katrain.log(f"[HumanStyleStrategy] Starting move generation", OUTPUT_DEBUG)
        
        if "human_kyu_rank" in self.settings:
            human_kyu_rank = round(self.settings["human_kyu_rank"])
            human_style = "rank" if self.settings["modern_style"] else "preaz"

            if human_kyu_rank <= 0:  # dan ranks
                rank_text = f"{1-human_kyu_rank}d"
            else:  # kyu ranks
                rank_text = f"{human_kyu_rank}k"

            human_profile = f"{human_style}_{rank_text}"
        else:
            pro_year = round(self.settings["pro_year"])
            human_profile = f"proyear_{pro_year}"
        
        self.game.katrain.log(f"[HumanStyleStrategy] Human profile string: {human_profile}", OUTPUT_DEBUG)
        
        # Define override settings (separate from includePolicy)
        # visits はここ（overrideSettings）では指定できない: request_analysis が top-level の
        # maxVisits を visits 引数（既定 config max_visits）から必ず入れ、そちらが優先される。
        # Stage1/Stage2 の実効 visits は config max_visits＝事後分析と常に同値（自動で揃う）
        override_settings = {
            "humanSLProfile": human_profile,
            "ignorePreRootHistory": False,
        }
        self.game.katrain.log(f"[HumanStyleStrategy] Override settings for engine: {override_settings}", OUTPUT_DEBUG)
        
        # Request analysis from engine - note includePolicy is a direct parameter
        analysis = None
        
        def set_analysis(a, partial_result):
            nonlocal analysis
            if not partial_result:
                self.game.katrain.log(f"[HumanStyleStrategy] Full analysis results received", OUTPUT_DEBUG)
                analysis = a
                # Log some analysis stats for debugging
                if a:
                    self.game.katrain.log(f"[HumanStyleStrategy] Analysis contains humanPolicy: {'humanPolicy' in a}", OUTPUT_DEBUG)
                    self.game.katrain.log(f"[HumanStyleStrategy] Analysis contains moveInfos: {len(a.get('moveInfos', []))} moves", OUTPUT_DEBUG)
                    if 'humanPolicy' in a:
                        policy_sum = sum(a['humanPolicy'])
                        policy_max = max(a['humanPolicy'])
                        self.game.katrain.log(f"[HumanStyleStrategy] Human policy sum: {policy_sum}, max: {policy_max}", OUTPUT_DEBUG)
            else:
                self.game.katrain.log(f"[HumanStyleStrategy] Received partial analysis results - ignoring", OUTPUT_DEBUG)

        def set_error(a):
            nonlocal error
            error = True
            self.game.katrain.log(f"[HumanStyleStrategy] Error in human analysis query: {a}", OUTPUT_ERROR)
            self.game.katrain.log(f"[HumanStyleStrategy] Will attempt to fall back to policy move", OUTPUT_DEBUG)
            
        error = False
        self.game.katrain.log(f"[HumanStyleStrategy] Getting engine for player", OUTPUT_DEBUG)
        engine = self.game.engines[self.cn.player]
        self.game.katrain.log(f"[HumanStyleStrategy] Using engine for player {self.cn.player}", OUTPUT_DEBUG)
        
        self.game.katrain.log(f"[HumanStyleStrategy] Requesting analysis with human profile settings", OUTPUT_DEBUG)
        hp_visits, clean_visits = self.stage_visits or (None, None)
        engine.request_analysis(
            self.cn,
            callback=set_analysis,
            error_callback=set_error,
            priority=PRIORITY_EXTRA_AI_QUERY,
            include_policy=True,
            visits=hp_visits,
            ownership=False if self.stage_visits else None,
            extra_settings=override_settings
        )
        self.game.katrain.log(f"[HumanStyleStrategy] Analysis request sent, waiting for results", OUTPUT_DEBUG)
        
        # Wait for analysis to complete
        wait_count = 0
        while not (error or analysis):
            self.raise_if_discarded()
            import time
            time.sleep(0.01)
            wait_count += 1
            if wait_count % 100 == 0:  # Log every 1 second
                self.game.katrain.log(f"[HumanStyleStrategy] Still waiting for analysis results ({wait_count/100:.1f}s)", OUTPUT_DEBUG)
            engine.check_alive(exception_if_dead=True)
        
        self.game.katrain.log(f"[HumanStyleStrategy] Finished waiting for analysis, error={error}, analysis received={analysis is not None}", OUTPUT_DEBUG)
            
        if error or not analysis:
            self.game.katrain.log(f"[HumanStyleStrategy] Analysis failed or returned empty", OUTPUT_DEBUG)
            # Fall back to policy
            policy_move = self.cn.policy_ranking[0][1] if self.cn.policy_ranking else None
            if policy_move:
                self.game.katrain.log(f"[HumanStyleStrategy] Falling back to top policy move: {policy_move.gtp()}", OUTPUT_DEBUG)
                return policy_move, "Falling back to policy move due to error in human analysis."
            else:
                self.game.katrain.log(f"[HumanStyleStrategy] No policy moves available for fallback - will return pass", OUTPUT_DEBUG)
                return Move(None, player=self.cn.next_player), "No valid moves found."
        
        # Check if human policy is available
        self.game.katrain.log(f"[HumanStyleStrategy] Processing analysis results", OUTPUT_DEBUG)
        if "humanPolicy" not in analysis:
            error_msg = "humanPolicy not found in analysis—have you downloaded and configured your human model yet?"
            raise Exception(error_msg)

        self.game.katrain.log(f"[HumanStyleStrategy] Human policy found in analysis", OUTPUT_DEBUG)
        board_size = self.game.board_size
        human_policy = analysis["humanPolicy"]

        # --- Stage 2: Unbiased score query (no humanSLProfile) ---
        # humanSLProfile付きクエリのscoreLeadはバイアスされるため、
        # 正確なスコアでフィルタリングするためにクリーンクエリを送信
        clean_override_settings = {
            "ignorePreRootHistory": False,
            "wideRootNoise": 0.0,
        }

        clean_analysis = None
        clean_error = False

        def set_clean_analysis(a, partial_result):
            nonlocal clean_analysis
            if not partial_result:
                self.game.katrain.log(f"[HumanStyleStrategy] Clean analysis results received", OUTPUT_DEBUG)
                clean_analysis = a

        def set_clean_error(a):
            nonlocal clean_error
            clean_error = True
            self.game.katrain.log(f"[HumanStyleStrategy] Error in clean analysis query: {a}", OUTPUT_ERROR)

        self.game.katrain.log(f"[HumanStyleStrategy] Requesting clean analysis (no humanSLProfile)", OUTPUT_DEBUG)
        engine.request_analysis(
            self.cn,
            callback=set_clean_analysis,
            error_callback=set_clean_error,
            priority=PRIORITY_EXTRA_AI_QUERY,
            include_policy=False,
            visits=clean_visits,
            extra_settings=clean_override_settings
        )

        wait_count = 0
        while not (clean_error or clean_analysis):
            self.raise_if_discarded()
            import time
            time.sleep(0.01)
            wait_count += 1
            if wait_count % 100 == 0:
                self.game.katrain.log(
                    f"[HumanStyleStrategy] Waiting for clean analysis ({wait_count/100:.1f}s)",
                    OUTPUT_DEBUG
                )
            engine.check_alive(exception_if_dead=True)

        # Build set of acceptable moves using moveInfos from KataGo search
        # Phase-based threshold: stricter in opening to avoid large blunders early
        # Opening boundary matches the game report definition (depth < 0.14 * board_squares)
        bx, by = self.game.board_size
        opening_boundary = math.ceil(0.14 * bx * by)  # e.g. 51 for 19x19, 24 for 13x13, 12 for 9x9
        if bx == 9 and by == 9:
            OPENING_THRESHOLD = 0.5   # 9路盤序盤: 0.5目以上の損失手は打たない
            NORMAL_THRESHOLD = 3.3    # 9路盤中盤・終盤: 3.3目以上の損失手は打たない
        else:
            OPENING_THRESHOLD = 2.8   # Stricter threshold in opening (3pt loss max)
            NORMAL_THRESHOLD = 5.6    # Normal threshold for mid/endgame
        current_move = self.cn.depth  # Move number (both players combined)
        BAD_MOVE_THRESHOLD = OPENING_THRESHOLD if current_move < opening_boundary else NORMAL_THRESHOLD
        # クリーンクエリのmoveInfosを優先使用（正確なスコア）、失敗時はバイアス付きにフォールバック
        if clean_analysis and not clean_error:
            move_infos = clean_analysis.get("moveInfos", [])
            self.game.katrain.log(
                f"[HumanStyleStrategy] Using CLEAN moveInfos ({len(move_infos)} moves) for score filter",
                OUTPUT_DEBUG
            )
        else:
            # Stage1 を浅くした手番は、その moveInfos が損の判定に使えないので通常解析の候補を使う
            move_infos = self.cn.candidate_moves if self.stage_visits else analysis.get("moveInfos", [])
            self.game.katrain.log(
                f"[HumanStyleStrategy] Clean query failed, falling back to biased moveInfos ({len(move_infos)} moves)",
                OUTPUT_DEBUG
            )
        good_moves = set()  # Only moves evaluated by KataGo and within threshold
        best_gtp_by_score = None  # 大差フィルター用（現在プレイヤーにとっての最善手GTP）
        # area scoringルール判定（中国・AGA・Tromp-Taylor・NZ・石計算）
        # territory scoring（日本・韓国）と異なり、ダメは1点の価値があるためパス判断に影響する
        _ruleset = self.cn.ruleset
        _rules = KataGoEngine.get_rules(_ruleset)
        is_area_scoring = (
            (isinstance(_rules, str) and _rules.lower() in ["chinese", "aga", "tromp-taylor", "new zealand", "stone_scoring"])
            or (isinstance(_rules, dict) and _rules.get("scoring", "").lower() == "area")
        )

        if move_infos:
            # player_sign: Black=+1, White=-1 (scoreLead is always from Black's perspective)
            player_sign = 1 if self.cn.next_player == "B" else -1
            # Use the best scoreLead for the current player (max for Black, min for White)
            best_score = max(mi.get("scoreLead", 0) * player_sign for mi in move_infos) / player_sign
            # 大差フィルター用: 現在プレイヤーにとっての最善手GTEを記録
            best_gtp_by_score = max(
                move_infos, key=lambda mi: mi.get("scoreLead", 0) * player_sign
            ).get("move", "")
            # 最善手がパスの場合は強制的にパス（9段がパスタイミングを間違えることはない）
            if best_gtp_by_score == "pass":
                self.game.katrain.log(f"[HumanStyleStrategy] Best move is pass, forcing pass", OUTPUT_DEBUG)
                return Move(None, player=self.cn.next_player), "Best move is pass, forcing pass."
            self.game.katrain.log(f"[HumanStyleStrategy] Move {current_move}: phase={'opening' if current_move < opening_boundary else 'normal'}, threshold={BAD_MOVE_THRESHOLD} (boundary={opening_boundary})", OUTPUT_DEBUG)
            self.game.katrain.log(f"[HumanStyleStrategy] Best move score: {best_score:.1f} (player={self.cn.next_player}), filtering moves losing {BAD_MOVE_THRESHOLD}+ pts", OUTPUT_DEBUG)
            for mi in move_infos:
                gtp_move = mi.get("move", "")
                score = mi.get("scoreLead", 0)
                loss = player_sign * (best_score - score)  # Correct sign for both Black and White
                if loss < BAD_MOVE_THRESHOLD:
                    good_moves.add(gtp_move)
            self.game.katrain.log(f"[HumanStyleStrategy] {len(good_moves)} moves pass score filter out of {len(move_infos)} searched", OUTPUT_DEBUG)

        # Create a list of moves with their human policy weights
        # Only include moves that KataGo evaluated as acceptable (in good_moves)
        moves = []
        filtered_count = 0
        has_filter = len(good_moves) > 0
        for x in range(board_size[0]):
            for y in range(board_size[1]):
                idx = (board_size[1] - y - 1) * board_size[0] + x
                if idx < len(human_policy) and human_policy[idx] > 0:
                    m = Move((x, y), player=self.cn.next_player)
                    if has_filter and m.gtp() not in good_moves:
                        filtered_count += 1
                    else:
                        moves.append((m, human_policy[idx]))

        # Add pass move if it has positive probability and is acceptable
        if len(human_policy) > board_size[0] * board_size[1] and human_policy[-1] > 0:
            if not has_filter or "pass" in good_moves:
                moves.append((Move(None, player=self.cn.next_player), human_policy[-1]))

        self.game.katrain.log(f"[HumanStyleStrategy] {len(moves)} candidate moves ({filtered_count} filtered out)", OUTPUT_DEBUG)

        # If all moves were filtered, fall back to the best move from search
        if not moves:
            self.game.katrain.log(f"[HumanStyleStrategy] All human moves filtered, using best search move", OUTPUT_DEBUG)
            if move_infos:
                # 9路・13路盤: best_gtp_by_score（スコア最善手）を優先
                # humanSLProfileの影響で最多探索手≠スコア最善手になる場合があるため
                # 19路盤: move_infos[0]（最多探索手）のままとする（デフォルト動作を維持）
                if (bx == 9 and by == 9 or bx == 13 and by == 13) and best_gtp_by_score:
                    best_gtp = best_gtp_by_score
                else:
                    best_gtp = move_infos[0].get("move", "pass")
                if best_gtp == "pass":
                    return Move(None, player=self.cn.next_player), "All human moves filtered, playing best move."
                else:
                    coords = Move.from_gtp(best_gtp, player=self.cn.next_player)
                    return coords, "All human moves filtered, playing best move."
            return Move(None, player=self.cn.next_player), "No valid moves found."

        # 2連星（序盤星打ち強制）フィルタ
        if self.settings.get("force_star_opening", False) and moves:
            target_stars = _compute_star_opening_targets(
                board_size, self.game.stones, self.cn.next_player, 2
            )

            if target_stars:
                # まず既存のmovesの中から星点候補を探す
                star_moves = [(m, w) for m, w in moves if m.coords in target_stars]
                if not star_moves:
                    # humanPolicyが0またはフィルタで除外されていた場合、直接Moveを生成して強制
                    for (sx, sy) in target_stars:
                        if 0 <= sx < board_size[0] and 0 <= sy < board_size[1]:
                            if self.game.board[sy][sx] == -1:  # 空きマスのみ
                                idx = (board_size[1] - sy - 1) * board_size[0] + sx
                                weight = human_policy[idx] if idx < len(human_policy) and human_policy[idx] > 0 else 1.0
                                star_moves.append((Move((sx, sy), player=self.cn.next_player), weight))
                if star_moves:
                    moves = star_moves
                    self.game.katrain.log(
                        f"[HumanStyleStrategy] force_star_opening: "
                        f"targets={[f'({c[0]},{c[1]})' for c in target_stars]}",
                        OUTPUT_DEBUG,
                    )

        # 終局閾値（big-win フィルター内の relax 判定にも使用）
        endgame_threshold = 32 if (bx == 9 and by == 9) else math.ceil(bx * by * 0.5)

        # passが候補手に含まれているかチェック
        if any(m.is_pass for m, _ in moves):
            if is_area_scoring:
                # area scoring（中国ルール等）ではダメ詰めが score-neutral なので、
                # 目数だけではパスの可否を決められない（_area_scoring_should_pass 参照）。
                # best_gtp_by_score == "pass" の場合は既に上で処理済み（強制パス済み）
                pass_mi = next((mi for mi in (move_infos or []) if mi.get("move") == "pass"), None)
                pass_loss = None
                if pass_mi is not None:
                    pass_loss = player_sign * (best_score - pass_mi.get("scoreLead", best_score))
                if _area_scoring_should_pass(moves, pass_loss):
                    self.game.katrain.log(
                        f"[HumanStyleStrategy] Area scoring: pass is top human move "
                        f"(loss={pass_loss:.2f}), forcing pass", OUTPUT_DEBUG
                    )
                    return Move(None, player=self.cn.next_player), "Area scoring: pass near-optimal, forcing pass."
                # ここに来た = パスは人間モデルの最上位ではない → passを候補から除外して続行
                moves_without_pass = [(m, w) for m, w in moves if not m.is_pass]
                if moves_without_pass:
                    moves = moves_without_pass
                    self.game.katrain.log(
                        f"[HumanStyleStrategy] Area scoring: pass removed from candidates "
                        f"(better non-pass moves exist, best={best_gtp_by_score})", OUTPUT_DEBUG
                    )
                    # fall through to normal selection
                else:
                    # passのみ候補にある（理論上ここには来ないはずだが安全弁）
                    if best_gtp_by_score and best_gtp_by_score != "pass":
                        return Move.from_gtp(best_gtp_by_score, player=self.cn.next_player), \
                            "Area scoring: playing best non-pass move."
                    return Move(None, player=self.cn.next_player), "Area scoring: no non-pass candidates."
            else:
                # territory scoring（日本・韓国ルール等）: 従来通り強制パス
                self.game.katrain.log(f"[HumanStyleStrategy] Pass is among candidates, forcing pass", OUTPUT_DEBUG)
                return Move(None, player=self.cn.next_player), "Pass is in candidates, forcing pass."

        # 終局時はhumanPolicy最上位手を選択（9段はヨセを間違えない）
        if current_move >= endgame_threshold:
            top_moves_sorted = sorted(moves, key=lambda x: -x[1])
            top_moves_str = "\n".join([f"#{i+1}: {m.gtp()} - {p:.1%}" for i, (m, p) in enumerate(top_moves_sorted[:5])])
            self.game.katrain.log(f"[HumanStyleStrategy] Endgame (move {current_move} >= {endgame_threshold}): playing top humanPolicy move", OUTPUT_DEBUG)
            self.game.katrain.log(f"[HumanStyleStrategy] Top 5 moves:\n{top_moves_str}", OUTPUT_DEBUG)
            move = top_moves_sorted[0][0]
            prob = top_moves_sorted[0][1]
            ai_thoughts = f"\n{top_moves_str}\n\nEndgame: played top move {move.gtp()} ({prob:.1%}). ({filtered_count} bad moves filtered)"
            return move, ai_thoughts

        top_moves = sorted(moves, key=lambda x: -x[1])
        top_moves_str = "\n".join([f"#{i+1}: {move.gtp()} - {prob:.1%}" for i, (move, prob) in enumerate(top_moves[:5])])
        self.game.katrain.log(f"[HumanStyleStrategy] Top 5 moves:\n{top_moves_str}", OUTPUT_DEBUG)

        # 拮抗タイブレーク用スコア・訪問数マップ（現プレイヤー視点・Stage2クリーン値）
        score_by_gtp = {}
        visits_by_gtp = {}
        if move_infos:
            for mi in move_infos:
                gtp = mi.get("move", "")
                score_by_gtp[gtp] = mi.get("scoreLead", 0) * player_sign
                visits_by_gtp[gtp] = mi.get("visits", 0)

        # First-impression deviation（全盤面）:
        # 第一感上位3位で損失0.5〜上限目の手を確定選択
        # 損失上限: 9路=1.5目、13路・19路=2.0目
        if (self.settings.get("first_impression_deviation", False)
                and (self.settings.get("first_impression_deviation_opening", False) or current_move >= opening_boundary)
                and top_moves and move_infos):
            loss_by_gtp = {}
            for mi in move_infos:
                score = mi.get("scoreLead", 0)
                loss_by_gtp[mi.get("move", "")] = player_sign * (best_score - score)

            dev_loss_max = 1.5 if (bx == 9 and by == 9) else 2.0
            _DEV_MIN_POLICY = 0.05  # humanPolicy < 5%の手はdeviation候補から除外
            deviation_candidates = []
            for m, w in top_moves[:3]:
                if w < _DEV_MIN_POLICY:
                    continue
                loss = loss_by_gtp.get(m.gtp(), 0.0)
                if 0.5 <= loss < dev_loss_max:
                    deviation_candidates.append((m, loss))

            # green_blend: 第一感1位が緑(0<loss<0.5)かつ非最善 → green_ratioで緑手or偏差手
            if (self.settings.get("first_impression_green_blend", False)
                    and deviation_candidates and top_moves):
                top1_move, top1_w = top_moves[0]
                top1_loss = loss_by_gtp.get(top1_move.gtp(), 0.0)
                if 0 < top1_loss < 0.5:
                    best_dev = min(deviation_candidates, key=lambda x: x[1])
                    green_ratio = self.settings.get("green_blend_green_ratio", 0.5)
                    if random.random() < green_ratio:
                        chosen_move, chosen_loss = top1_move, top1_loss
                        blend_label = "green"
                    else:
                        chosen_move, chosen_loss = best_dev
                        blend_label = "dev"
                    self.game.katrain.log(
                        f"[HumanStyleStrategy] First-impression green-blend({blend_label}): "
                        f"{chosen_move.gtp()} (loss={chosen_loss:.1f})",
                        OUTPUT_DEBUG
                    )
                    ai_thoughts = (
                        f"\n{top_moves_str}\n\nFirst-impression green-blend({blend_label}): "
                        f"played {chosen_move.gtp()} (loss={chosen_loss:.1f}). "
                        f"({filtered_count} bad moves filtered)"
                    )
                    return chosen_move, ai_thoughts

            if deviation_candidates:
                best_dev = min(deviation_candidates, key=lambda x: x[1])
                self.game.katrain.log(
                    f"[HumanStyleStrategy] First-impression deviation: {best_dev[0].gtp()} "
                    f"(loss={best_dev[1]:.1f})",
                    OUTPUT_DEBUG
                )
                ai_thoughts = (
                    f"\n{top_moves_str}\n\nFirst-impression deviation: played {best_dev[0].gtp()} "
                    f"(loss={best_dev[1]:.1f}). ({filtered_count} bad moves filtered)"
                )
                return best_dev[0], ai_thoughts

        # 拮抗タイブレーク: 以下いずれかで発動 → スコア差2目以上なら高スコア手を確定選択
        # 1. humanPolicy比が5%以内（humanPolicy拮抗）
        # 2. Stage2 visitsがtop2 > top1 × 2.0（visits逆転: MCTSがhumanPolicy2位を実際には1位と判断）
        # 3. top2 visits ≥ top1 visits（visits同数・MCTSがtop1を優遇していない）
        _TIEBREAK_WEIGHT_RATIO = 1.05
        _TIEBREAK_VISITS_REVERSAL_RATIO = 2.0
        _TIEBREAK_SCORE_DIFF = 2.0
        if len(top_moves) >= 2 and score_by_gtp:
            top1_move, top1_w = top_moves[0]
            top2_move, top2_w = top_moves[1]
            top1_visits = visits_by_gtp.get(top1_move.gtp(), 0)
            top2_visits = visits_by_gtp.get(top2_move.gtp(), 0)
            is_policy_close = top2_w > 0 and top1_w / top2_w < _TIEBREAK_WEIGHT_RATIO
            is_visits_reversal = top2_visits > top1_visits * _TIEBREAK_VISITS_REVERSAL_RATIO
            is_mcts_nonprefer = top1_visits > 0 and top2_visits >= top1_visits
            if is_policy_close or is_visits_reversal or is_mcts_nonprefer:
                s1 = score_by_gtp.get(top1_move.gtp())
                s2 = score_by_gtp.get(top2_move.gtp())
                if s1 is not None and s2 is not None and abs(s1 - s2) >= _TIEBREAK_SCORE_DIFF:
                    winner = top1_move if s1 > s2 else top2_move
                    loser = top2_move if s1 > s2 else top1_move
                    trigger = "policy" if is_policy_close else ("visits_reversal" if is_visits_reversal else "mcts_nonprefer")
                    self.game.katrain.log(
                        f"[HumanStyleStrategy] Tiebreak({trigger}): {winner.gtp()} over {loser.gtp()} "
                        f"(score diff={abs(s1-s2):.1f}pt, "
                        f"policy_ratio={top1_w/top2_w:.3f}, visits={top1_visits}/{top2_visits})",
                        OUTPUT_DEBUG,
                    )
                    ai_thoughts = (
                        f"\n{top_moves_str}\n\nScore tiebreak({trigger}): played {winner.gtp()} "
                        f"(score diff={abs(s1-s2):.1f}pt). ({filtered_count} bad moves filtered)"
                    )
                    return winner, ai_thoughts

        selected = weighted_selection_without_replacement(moves, 1)[0]
        move = selected[0]
        prob = selected[1]

        selected_rank = next((i+1 for i, (m, _) in enumerate(top_moves) if m.gtp() == move.gtp()), "?")

        self.game.katrain.log(f"[HumanStyleStrategy] Selected move {move.gtp()} (prob={prob:.4f})", OUTPUT_DEBUG)
        ai_thoughts = f"\n{top_moves_str}\n\nPlayed move {move.gtp()} ({prob:.1%}) as the #{selected_rank} top move. ({filtered_count} bad moves filtered)"
        return move, ai_thoughts


@register_strategy(AI_DIVERGE)
class DivergenceStrategy(AIStrategy):
    """Strategy that reduces AI move match rate while maintaining strength.

    Algorithm:
      Stage 1: humanSL query → humanPolicy[]
      Stage 2: clean query   → moveInfos[] with accurate scoreLead
      Score:   divergence_score[i] = humanPolicy[i] * (order[i] + 1)^divergence_power
      Filter:  loss > diverge_score_filter を除外
      Fallback: 候補 ≤ 3 の場合は humanPolicy のみ使用（divergence 無効化）
    """

    def __init__(self, game: Game, ai_settings: Dict):
        super().__init__(game, ai_settings)
        self.game.katrain.log(
            f"[DivergenceStrategy] Initializing with settings: {ai_settings}",
            OUTPUT_DEBUG,
        )

    def generate_move(self) -> Tuple[Move, str]:
        self.game.katrain.log(f"[DivergenceStrategy] Starting move generation", OUTPUT_DEBUG)

        human_kyu_rank = round(self.settings.get("human_kyu_rank", -8))
        if human_kyu_rank <= 0:
            rank_text = f"{1 - human_kyu_rank}d"
        else:
            rank_text = f"{human_kyu_rank}k"
        human_profile = f"rank_{rank_text}"

        divergence_power = float(self.settings.get("divergence_power", 0.5))
        score_filter = float(self.settings.get("diverge_score_filter", 2.5))

        self.game.katrain.log(
            f"[DivergenceStrategy] profile={human_profile}, "
            f"divergence_power={divergence_power}, score_filter={score_filter}",
            OUTPUT_DEBUG,
        )

        # --- Stage 1: humanSL クエリ（humanPolicy 取得） ---
        analysis = None
        error = False

        def set_analysis(a, partial_result):
            nonlocal analysis
            if not partial_result:
                analysis = a

        def set_error(a):
            nonlocal error
            error = True
            self.game.katrain.log(f"[DivergenceStrategy] Stage1 error: {a}", OUTPUT_ERROR)

        engine = self.game.engines[self.cn.player]
        engine.request_analysis(
            self.cn,
            callback=set_analysis,
            error_callback=set_error,
            priority=PRIORITY_EXTRA_AI_QUERY,
            include_policy=True,
            extra_settings={
                "humanSLProfile": human_profile,
                "ignorePreRootHistory": False,
            },
        )

        while not (error or analysis):
            self.raise_if_discarded()
            time.sleep(0.01)
            engine.check_alive(exception_if_dead=True)

        if error or not analysis or "humanPolicy" not in analysis:
            self.game.katrain.log(
                f"[DivergenceStrategy] Stage1 failed, falling back to policy", OUTPUT_DEBUG
            )
            policy_move = self.cn.policy_ranking[0][1] if self.cn.policy_ranking else None
            if policy_move:
                return policy_move, "DivergenceStrategy: fallback to policy (Stage1 error)."
            return Move(None, player=self.cn.next_player), "DivergenceStrategy: no valid moves."

        human_policy = analysis["humanPolicy"]
        bx, by = self.game.board_size

        # --- Stage 2: クリーンクエリ（正確な scoreLead 取得） ---
        # humanSLProfile 付きクエリの scoreLead はバイアスされるため、
        # Stage2 のクリーン値を損失フィルタ判定に使用する
        clean_analysis = None
        clean_error = False

        def set_clean_analysis(a, partial_result):
            nonlocal clean_analysis
            if not partial_result:
                clean_analysis = a

        def set_clean_error(a):
            nonlocal clean_error
            clean_error = True
            self.game.katrain.log(f"[DivergenceStrategy] Stage2 error: {a}", OUTPUT_ERROR)

        engine.request_analysis(
            self.cn,
            callback=set_clean_analysis,
            error_callback=set_clean_error,
            priority=PRIORITY_EXTRA_AI_QUERY,
            include_policy=False,
            extra_settings={
                "ignorePreRootHistory": False,
                "wideRootNoise": 0.0,
            },
        )

        while not (clean_error or clean_analysis):
            self.raise_if_discarded()
            time.sleep(0.01)
            engine.check_alive(exception_if_dead=True)

        if clean_analysis and not clean_error:
            move_infos = clean_analysis.get("moveInfos", [])
            self.game.katrain.log(
                f"[DivergenceStrategy] Using clean moveInfos ({len(move_infos)} moves)",
                OUTPUT_DEBUG,
            )
        else:
            move_infos = analysis.get("moveInfos", [])
            self.game.katrain.log(
                f"[DivergenceStrategy] Stage2 failed, using biased moveInfos "
                f"({len(move_infos)} moves)",
                OUTPUT_DEBUG,
            )

        # moveInfos が空の場合は humanPolicy 最上位手を返す
        if not move_infos:
            self.game.katrain.log(
                f"[DivergenceStrategy] No moveInfos, using top humanPolicy", OUTPUT_DEBUG
            )
            top_idx = max(range(len(human_policy)), key=lambda i: human_policy[i])
            x = top_idx % bx
            y = by - 1 - (top_idx // bx)
            return Move((x, y), player=self.cn.next_player), "No moveInfos available."

        # player_sign: Black=+1, White=-1（scoreLead は常に Black 視点）
        player_sign = 1 if self.cn.next_player == "B" else -1

        # best_score: 現在プレイヤー視点での最善スコア（Black=max, White=min scoreLead）
        best_score = (
            max(mi.get("scoreLead", 0) * player_sign for mi in move_infos) / player_sign
        )

        # order=0 の手がパスなら強制パス
        order0_mi = next(
            (mi for mi in move_infos if mi.get("order", 999) == 0), move_infos[0]
        )
        if order0_mi.get("move") == "pass":
            return Move(None, player=self.cn.next_player), "Best move is pass, forcing pass."

        # 候補手の divergence スコアを計算
        # divergence_score[i] = humanPolicy[i] × (order[i] + 1)^divergence_power
        # order が大きい（AI が低く評価）ほどブーストが大きくなる
        candidates = []  # [(Move, divergence_score, humanPolicy, order, loss)]
        for i, mi in enumerate(move_infos):
            gtp = mi.get("move", "")
            if not gtp or gtp == "pass":
                continue
            order = mi.get("order", i)
            score = mi.get("scoreLead", 0)
            loss = player_sign * (best_score - score)  # 正値 = 現在プレイヤーにとって損

            if loss > score_filter:
                continue  # スコアフィルタ: 損失過大な手を除外

            try:
                m = Move.from_gtp(gtp, player=self.cn.next_player)
            except Exception:
                continue
            if m.coords is None:
                continue
            x, y = m.coords
            idx = (by - y - 1) * bx + x
            if idx < 0 or idx >= len(human_policy):
                continue

            hp = human_policy[idx]
            if hp <= 0:
                continue  # humanPolicy=0 の手は選択候補から除外
            div_score = hp * ((order + 1) ** divergence_power)
            candidates.append((m, div_score, hp, order, loss))

        self.game.katrain.log(
            f"[DivergenceStrategy] {len(candidates)} candidates after score filter "
            f"(filter={score_filter})",
            OUTPUT_DEBUG,
        )

        # フォールバック: スコアフィルタ後に候補が0の場合、フィルタを解除して再構築
        if not candidates:
            self.game.katrain.log(
                f"[DivergenceStrategy] No candidates after filter, relaxing to all moveInfos",
                OUTPUT_DEBUG,
            )
            for i, mi in enumerate(move_infos):
                gtp = mi.get("move", "")
                if not gtp or gtp == "pass":
                    continue
                try:
                    m = Move.from_gtp(gtp, player=self.cn.next_player)
                except Exception:
                    continue
                if m.coords is None:
                    continue
                x, y = m.coords
                idx = (by - y - 1) * bx + x
                if idx < 0 or idx >= len(human_policy):
                    continue
                hp = human_policy[idx]
                candidates.append((m, hp, hp, mi.get("order", i), 999.0))

        # それでも候補が無ければ AI 最善手を返す
        if not candidates:
            best_gtp = move_infos[0].get("move", "pass")
            if best_gtp == "pass":
                return Move(None, player=self.cn.next_player), "Fallback: pass."
            return Move.from_gtp(best_gtp, player=self.cn.next_player), "Fallback: best AI move."

        # 候補が ≤3 手の場合は divergence を無効化（humanPolicy のみで選択）
        # → 「ほぼ1択」局面でも自然な手を打てる
        if len(candidates) <= 3:
            self.game.katrain.log(
                f"[DivergenceStrategy] ≤3 candidates, disabling divergence (humanPolicy only)",
                OUTPUT_DEBUG,
            )
            weighted_moves = [(m, hp) for m, _, hp, _, _ in candidates]
        else:
            weighted_moves = [(m, div_score) for m, div_score, _, _, _ in candidates]

        # 重み付き確率選択（weighted_selection_without_replacement は item[1] を重みとして使用）
        selected = weighted_selection_without_replacement(weighted_moves, 1)[0]
        move = selected[0]

        top5_sorted = sorted(candidates, key=lambda c: -c[1])[:5]
        top5_str = "\n".join(
            f"#{j+1}: {m.gtp()} (div={ds:.4f}, hp={hp:.3f}, order={ord_}, loss={ls:.2f})"
            for j, (m, ds, hp, ord_, ls) in enumerate(top5_sorted)
        )
        chosen_order = next(
            (ord_ for m2, _, _, ord_, _ in candidates if m2.gtp() == move.gtp()), "?"
        )
        ai_thoughts = (
            f"\n{top5_str}\n\n"
            f"DivergenceStrategy: played {move.gtp()} "
            f"(power={divergence_power}, filter={score_filter}, AI_order={chosen_order})"
        )

        self.game.katrain.log(
            f"[DivergenceStrategy] Selected {move.gtp()} (AI order={chosen_order})",
            OUTPUT_DEBUG,
        )
        return move, ai_thoughts


@register_strategy(AI_SIEGE)
class SiegeStrategy(AIStrategy):
    """攻城戦略 — 序盤は地を譲り、中盤以降に大石を攻めて逆転を狙う"""

    def generate_move(self) -> Tuple[Move, str]:
        self.game.katrain.log(f"[SiegeStrategy] Starting move generation", OUTPUT_DEBUG)

        self.wait_for_analysis()

        board_size = self.game.board_size
        bx = board_size[0]

        # 既定値は盤サイズ共通（＝同梱 config.json の値）。config には全キーがあるので、ここに盤別の既定を
        # 書いても使われない（2026-09-18 まで 13路用 25/4/3.0/4.0/2.5 を持っていたが一度も効いていなかった）。
        # 盤ごとに値を変えるなら盤別キー（jigo_endgame_move_13 のような `_13` 接尾辞）を config に足す
        transition_move = self.settings.get("siege_transition_move", 40)
        min_group_size = self.settings.get("siege_min_group_size", 5)
        concede_max_loss = self.settings.get("concede_max_loss", 4.0)
        max_loss = self.settings.get("siege_max_loss", 5.0)
        proximity_stddev = self.settings.get("siege_proximity_stddev", 3.0)
        instability_min = self.settings.get("siege_instability_min", 0.3)

        self.game.katrain.log(
            f"[SiegeStrategy] Settings: transition={transition_move}, min_group={min_group_size}, "
            f"concede_loss={concede_max_loss}, max_loss={max_loss}, prox_std={proximity_stddev}, instab_min={instability_min}",
            OUTPUT_DEBUG,
        )

        # --- Stage 1: humanSLProfile付きクエリ（9段固定） ---
        human_profile = "rank_9d"
        override_settings = {
            "humanSLProfile": human_profile,
            "ignorePreRootHistory": False,
        }
        self.game.katrain.log(f"[SiegeStrategy] Stage 1: requesting humanSL analysis ({human_profile})", OUTPUT_DEBUG)

        analysis = None
        error = False

        def set_analysis(a, partial_result):
            nonlocal analysis
            if not partial_result:
                analysis = a

        def set_error(a):
            nonlocal error
            error = True
            self.game.katrain.log(f"[SiegeStrategy] Error in Stage 1: {a}", OUTPUT_ERROR)

        engine = self.game.engines[self.cn.player]
        engine.request_analysis(
            self.cn,
            callback=set_analysis,
            error_callback=set_error,
            priority=PRIORITY_EXTRA_AI_QUERY,
            include_policy=True,
            extra_settings=override_settings,
        )

        while not (error or analysis):
            self.raise_if_discarded()
            time.sleep(0.01)
            engine.check_alive(exception_if_dead=True)

        if error or not analysis or "humanPolicy" not in analysis:
            self.game.katrain.log(f"[SiegeStrategy] Stage 1 failed, falling back to standard policy", OUTPUT_DEBUG)
            candidate_moves = self.cn.candidate_moves
            if not candidate_moves:
                return Move(None, player=self.cn.next_player), "No candidate moves found, passing."
            top_move = Move.from_gtp(candidate_moves[0]["move"], player=self.cn.next_player)
            if top_move.is_pass:
                return top_move, "Top move is pass."
            current_move = self.cn.depth
            total_moves = bx * board_size[1]
            force_transition = current_move >= int(total_moves * 0.6)
            targets = find_targets(self.game, self.cn, min_group_size, instability_min)
            has_target = len(targets) > 0
            in_attack_phase = (current_move >= transition_move and has_target) or force_transition
            if in_attack_phase:
                return self._generate_attack_fallback(candidate_moves, targets, max_loss, proximity_stddev)
            else:
                return self._generate_concede_fallback(candidate_moves, concede_max_loss)

        human_policy = analysis["humanPolicy"]

        # --- Stage 2: クリーンクエリ（正確なスコア取得） ---
        clean_override_settings = {
            "ignorePreRootHistory": False,
            "wideRootNoise": 0.0,
        }
        clean_analysis = None
        clean_error = False

        def set_clean_analysis(a, partial_result):
            nonlocal clean_analysis
            if not partial_result:
                clean_analysis = a

        def set_clean_error(a):
            nonlocal clean_error
            clean_error = True
            self.game.katrain.log(f"[SiegeStrategy] Error in Stage 2: {a}", OUTPUT_ERROR)

        self.game.katrain.log(f"[SiegeStrategy] Stage 2: requesting clean analysis", OUTPUT_DEBUG)
        engine.request_analysis(
            self.cn,
            callback=set_clean_analysis,
            error_callback=set_clean_error,
            priority=PRIORITY_EXTRA_AI_QUERY,
            include_policy=False,
            extra_settings=clean_override_settings,
        )

        while not (clean_error or clean_analysis):
            self.raise_if_discarded()
            time.sleep(0.01)
            engine.check_alive(exception_if_dead=True)

        if clean_analysis and not clean_error:
            move_infos = clean_analysis.get("moveInfos", [])
            self.game.katrain.log(f"[SiegeStrategy] Using clean moveInfos ({len(move_infos)} moves)", OUTPUT_DEBUG)
        else:
            move_infos = analysis.get("moveInfos", [])
            self.game.katrain.log(f"[SiegeStrategy] Clean query failed, using Stage 1 moveInfos", OUTPUT_DEBUG)

        # --- スコア計算の前処理 ---
        player_sign = 1 if self.cn.next_player == "B" else -1
        best_score = None
        best_gtp_by_score = None
        if move_infos:
            best_score = max(mi.get("scoreLead", 0) * player_sign for mi in move_infos) / player_sign
            best_gtp_by_score = max(
                move_infos, key=lambda mi: mi.get("scoreLead", 0) * player_sign
            ).get("move", "")

            if best_gtp_by_score == "pass":
                self.game.katrain.log(f"[SiegeStrategy] Best move is pass, forcing pass", OUTPUT_DEBUG)
                return Move(None, player=self.cn.next_player), "Best move is pass, forcing pass."

        # area scoringルール判定
        _ruleset = self.cn.ruleset
        _rules = KataGoEngine.get_rules(_ruleset)
        is_area_scoring = (
            (isinstance(_rules, str) and _rules.lower() in ["chinese", "aga", "tromp-taylor", "new zealand", "stone_scoring"])
            or (isinstance(_rules, dict) and _rules.get("scoring", "").lower() == "area")
        )

        current_move = self.cn.depth
        total_moves = bx * board_size[1]
        force_transition = current_move >= int(total_moves * 0.6)

        targets = find_targets(self.game, self.cn, min_group_size, instability_min)
        has_target = len(targets) > 0
        in_attack_phase = (current_move >= transition_move and has_target) or force_transition

        if in_attack_phase:
            phase = "attack (forced)" if force_transition and not has_target else "attack"
            self.game.katrain.log(f"[SiegeStrategy] Phase: {phase}, move={current_move}, targets={len(targets)}", OUTPUT_DEBUG)
            return self._generate_attack(
                human_policy, move_infos, targets, max_loss, proximity_stddev,
                player_sign, best_score, best_gtp_by_score, is_area_scoring,
            )
        else:
            self.game.katrain.log(f"[SiegeStrategy] Phase: concede, move={current_move}", OUTPUT_DEBUG)
            return self._generate_concede(
                human_policy, move_infos, concede_max_loss,
                player_sign, best_score, best_gtp_by_score, is_area_scoring,
            )

    def _generate_concede(self, human_policy, move_infos, concede_max_loss,
                          player_sign, best_score, best_gtp_by_score, is_area_scoring):
        """序盤フェーズ: humanPolicy × concede_score で地を譲る手を選択する。"""
        board_size = self.game.board_size
        bx, by = board_size

        # --- Stage 2 moveInfosで悪手フィルタ ---
        good_moves = set()
        if move_infos and best_score is not None:
            for mi in move_infos:
                gtp_move = mi.get("move", "")
                score = mi.get("scoreLead", 0)
                loss = player_sign * (best_score - score)
                if loss <= concede_max_loss:
                    good_moves.add(gtp_move)

            self.game.katrain.log(
                f"[SiegeStrategy:concede] {len(good_moves)} moves pass score filter out of {len(move_infos)} "
                f"(threshold={concede_max_loss})",
                OUTPUT_DEBUG,
            )

        # --- スコア情報をdict化 ---
        score_by_gtp = {}
        if move_infos:
            for mi in move_infos:
                score_by_gtp[mi.get("move", "")] = mi.get("scoreLead", 0)

        # --- humanPolicy × concede_score で候補構築 ---
        has_filter = len(good_moves) > 0
        moves = []
        filtered_count = 0
        for x in range(bx):
            for y in range(by):
                idx = (by - y - 1) * bx + x
                if idx < len(human_policy) and human_policy[idx] > 0:
                    m = Move((x, y), player=self.cn.next_player)
                    if has_filter and m.gtp() not in good_moves:
                        filtered_count += 1
                        continue

                    hp_weight = human_policy[idx]

                    # concede_score: 損失が大きいほど高い重み（地を譲る手を優先）
                    gtp = m.gtp()
                    if gtp in score_by_gtp and best_score is not None:
                        score = score_by_gtp[gtp]
                        loss = player_sign * (best_score - score)
                        concede_score = min(max(loss, 0), concede_max_loss) / concede_max_loss
                        concede_score = max(concede_score, 0.05)
                    else:
                        concede_score = 0.5  # スコア不明の手はデフォルト中間値

                    weight = hp_weight * concede_score
                    moves.append((m, weight))

        # passが候補に含まれるか確認
        pass_idx = bx * by
        if pass_idx < len(human_policy) and human_policy[pass_idx] > 0:
            if not has_filter or "pass" in good_moves:
                moves.append((Move(None, player=self.cn.next_player), human_policy[pass_idx]))

        self.game.katrain.log(
            f"[SiegeStrategy:concede] {len(moves)} candidate moves ({filtered_count} filtered)",
            OUTPUT_DEBUG,
        )

        # フォールバック
        if not moves:
            self.game.katrain.log(f"[SiegeStrategy:concede] No valid moves, playing best move", OUTPUT_DEBUG)
            if best_gtp_by_score and best_gtp_by_score != "pass":
                return Move.from_gtp(best_gtp_by_score, player=self.cn.next_player), "Concede fallback: no valid moves."
            if move_infos:
                fb = move_infos[0].get("move", "pass")
                if fb == "pass":
                    return Move(None, player=self.cn.next_player), "Concede fallback: pass."
                return Move.from_gtp(fb, player=self.cn.next_player), "Concede fallback: best search move."
            return Move(None, player=self.cn.next_player), "Concede fallback: no moves."

        # --- pass処理（area scoring） ---
        if any(m.is_pass for m, _ in moves):
            if is_area_scoring:
                # ダメ詰めが score-neutral なので目数だけでは決められない
                # （_area_scoring_should_pass 参照）
                pass_mi = next((mi for mi in (move_infos or []) if mi.get("move") == "pass"), None)
                pass_loss = None
                if pass_mi is not None and best_score is not None:
                    pass_loss = player_sign * (best_score - pass_mi.get("scoreLead", best_score))
                if _area_scoring_should_pass(moves, pass_loss):
                    self.game.katrain.log(
                        f"[SiegeStrategy:concede] Area scoring: pass is top human move "
                        f"(loss={pass_loss:.2f}), forcing pass",
                        OUTPUT_DEBUG,
                    )
                    return Move(None, player=self.cn.next_player), "Area scoring: pass near-optimal, forcing pass."
                moves_no_pass = [(m, w) for m, w in moves if not m.is_pass]
                if moves_no_pass:
                    moves = moves_no_pass
                else:
                    if best_gtp_by_score and best_gtp_by_score != "pass":
                        return Move.from_gtp(best_gtp_by_score, player=self.cn.next_player), \
                            "Area scoring: playing best non-pass move."
                    return Move(None, player=self.cn.next_player), "Area scoring: no non-pass candidates."
            else:
                return Move(None, player=self.cn.next_player), "Pass is in candidates, forcing pass."

        # --- 安全弁: 最高重み候補のlossが閾値以上なら最善スコア手に強制切替 ---
        _SAFETY_LOSS_THRESHOLD = 4.0
        if moves and move_infos and best_gtp_by_score:
            top_move_candidate, _ = max(moves, key=lambda x: x[1])
            top_gtp = top_move_candidate.gtp()
            if top_gtp in score_by_gtp and top_gtp != best_gtp_by_score:
                top_loss = player_sign * (best_score - score_by_gtp[top_gtp])
                if top_loss >= _SAFETY_LOSS_THRESHOLD:
                    self.game.katrain.log(
                        f"[SiegeStrategy:concede] Safety valve: top weighted {top_gtp} "
                        f"loss={top_loss:.2f} >= {_SAFETY_LOSS_THRESHOLD}, "
                        f"forcing best-score move {best_gtp_by_score}",
                        OUTPUT_DEBUG,
                    )
                    if best_gtp_by_score == "pass":
                        return Move(None, player=self.cn.next_player), "Safety valve: best move is pass."
                    return Move.from_gtp(best_gtp_by_score, player=self.cn.next_player), (
                        f"Safety valve: top weighted {top_gtp} had loss={top_loss:.2f}, "
                        f"forced best-score move {best_gtp_by_score}."
                    )

        # --- エンドゲーム: 戦略重みを無視してtop humanPolicy ---
        endgame_threshold = 32 if (bx == 9 and by == 9) else math.ceil(bx * by * 0.5)
        current_move = self.cn.depth
        if current_move >= endgame_threshold:
            endgame_moves = []
            for x in range(bx):
                for y in range(by):
                    idx = (by - y - 1) * bx + x
                    if idx < len(human_policy) and human_policy[idx] > 0:
                        m = Move((x, y), player=self.cn.next_player)
                        if not has_filter or m.gtp() in good_moves:
                            endgame_moves.append((m, human_policy[idx]))
            if endgame_moves:
                top_move = max(endgame_moves, key=lambda x: x[1])
                self.game.katrain.log(
                    f"[SiegeStrategy:concede] Endgame: playing top humanPolicy move {top_move[0].gtp()}",
                    OUTPUT_DEBUG,
                )
                return top_move[0], f"Endgame: played top humanPolicy move {top_move[0].gtp()}."

        # --- タイブレーク ---
        _TIEBREAK_WEIGHT_RATIO = 1.05
        _TIEBREAK_SCORE_DIFF = 2.0
        top5 = sorted(moves, key=lambda x: -x[1])[:5]
        if len(top5) >= 2 and move_infos:
            _score_by_gtp_tb = {mi.get("move", ""): mi.get("scoreLead", 0) * player_sign for mi in move_infos}
            _visits_by_gtp = {mi.get("move", ""): mi.get("visits", 0) for mi in move_infos}
            top1_move, top1_w = top5[0]
            top2_move, top2_w = top5[1]
            top1_visits = _visits_by_gtp.get(top1_move.gtp(), 0)
            top2_visits = _visits_by_gtp.get(top2_move.gtp(), 0)
            is_policy_close = top2_w > 0 and top1_w / top2_w < _TIEBREAK_WEIGHT_RATIO
            is_visits_reversal = top2_visits > top1_visits * 2.0
            is_mcts_nonprefer = top1_visits > 0 and top2_visits >= top1_visits
            if is_policy_close or is_visits_reversal or is_mcts_nonprefer:
                s1 = _score_by_gtp_tb.get(top1_move.gtp())
                s2 = _score_by_gtp_tb.get(top2_move.gtp())
                if s1 is not None and s2 is not None and abs(s1 - s2) >= _TIEBREAK_SCORE_DIFF:
                    winner = top1_move if s1 > s2 else top2_move
                    loser = top2_move if s1 > s2 else top1_move
                    trigger = "policy" if is_policy_close else ("visits_reversal" if is_visits_reversal else "mcts_nonprefer")
                    self.game.katrain.log(
                        f"[SiegeStrategy:concede] Tiebreak({trigger}): {winner.gtp()} over {loser.gtp()} "
                        f"(score diff={abs(s1-s2):.1f}pt)",
                        OUTPUT_DEBUG,
                    )
                    return winner, f"Siege[concede] tiebreak({trigger}): played {winner.gtp()} (score diff={abs(s1-s2):.1f}pt)."

        # --- デバッグ: 上位5手表示 ---
        top_str = "\n".join([f"#{i+1}: {m.gtp()} weight={w:.4f}" for i, (m, w) in enumerate(top5)])
        self.game.katrain.log(f"[SiegeStrategy:concede] Top 5:\n{top_str}", OUTPUT_DEBUG)

        # --- 重み付き選択 ---
        selected = weighted_selection_without_replacement(moves, 1)[0]
        aimove = selected[0]
        ai_thoughts = (
            f"Siege[concede]: {len(moves)} candidates within {concede_max_loss}pt. "
            f"Selected {aimove.gtp()} (weight={selected[1]:.4f}). ({filtered_count} filtered)"
        )
        self.game.katrain.log(f"[SiegeStrategy:concede] Selected: {aimove.gtp()}", OUTPUT_DEBUG)
        return aimove, ai_thoughts

    def _generate_concede_fallback(self, candidate_moves, concede_max_loss):
        """序盤フェーズ: 最善手を避けつつ地を譲る手を選択する。"""
        player_sign = 1 if self.cn.next_player == "B" else -1
        best_score = max(player_sign * mi["scoreLead"] for mi in candidate_moves)

        policy = self.cn.policy
        board_size = self.game.board_size
        policy_grid = var_to_grid(policy, board_size) if policy else None

        weighted_moves = []
        for mi in candidate_moves:
            gtp_move = mi.get("move", "")
            if gtp_move == "pass":
                continue
            score = mi.get("scoreLead", 0)
            loss = player_sign * (best_score - player_sign * score)

            if loss > concede_max_loss:
                continue

            move = Move.from_gtp(gtp_move, player=self.cn.next_player)
            if move.coords is None:
                continue

            x, y = move.coords
            if policy_grid:
                pol = policy_grid[y][x]
            else:
                pol = mi.get("prior", 0.01)
            pol = max(pol, 1e-6)

            concede_score = min(loss, concede_max_loss) / concede_max_loss
            concede_score = max(concede_score, 0.05)

            weight = pol * concede_score
            weighted_moves.append((loss, weight, move))

        if not weighted_moves:
            self.game.katrain.log(f"[SiegeStrategy:concede] No valid moves, playing best move", OUTPUT_DEBUG)
            return Move.from_gtp(candidate_moves[0]["move"], player=self.cn.next_player), "Concede fallback: no valid moves."

        top5 = heapq.nlargest(5, weighted_moves, key=lambda t: t[1])
        self.game.katrain.log(f"[SiegeStrategy:concede] Top 5 weighted moves:", OUTPUT_DEBUG)
        for i, (l, w, m) in enumerate(top5):
            self.game.katrain.log(f"  #{i+1}: {m.gtp()} loss={l:.2f} weight={w:.4f}", OUTPUT_DEBUG)

        selected = weighted_selection_without_replacement(weighted_moves, 1)[0]
        aimove = selected[2]
        ai_thoughts = (
            f"Siege[concede]: {len(weighted_moves)} candidates within {concede_max_loss}pt. "
            f"Selected {aimove.gtp()} (loss={selected[0]:.1f})."
        )
        self.game.katrain.log(f"[SiegeStrategy:concede] Selected: {aimove.gtp()} loss={selected[0]:.2f}", OUTPUT_DEBUG)
        return aimove, ai_thoughts

    def _generate_attack(self, human_policy, move_infos, targets, max_loss, proximity_stddev,
                         player_sign, best_score, best_gtp_by_score, is_area_scoring):
        """攻撃フェーズ: humanPolicy × proximity × instability で着手選択する。"""
        board_size = self.game.board_size
        bx, by = board_size
        prox_var = proximity_stddev ** 2

        # ターゲット情報
        if targets:
            primary_target = targets[0]
            target_instability = primary_target[1]
            target_coords = primary_target[2]
            if len(targets) > 1:
                target_coords = target_coords | targets[1][2]
        else:
            target_instability = 0.5
            target_coords = set()
            for s in self.game.stones:
                if s.player != self.cn.next_player and s.coords:
                    target_coords.add(s.coords)
            if not target_coords:
                if best_gtp_by_score and best_gtp_by_score != "pass":
                    return Move.from_gtp(best_gtp_by_score, player=self.cn.next_player), "Attack: no opponent stones."
                return Move(None, player=self.cn.next_player), "Attack: no opponent stones, passing."

        # --- Stage 2 moveInfosで悪手フィルタ ---
        good_moves = set()
        if move_infos and best_score is not None:
            for mi in move_infos:
                gtp_move = mi.get("move", "")
                score = mi.get("scoreLead", 0)
                loss = player_sign * (best_score - score)
                if loss <= max_loss:
                    good_moves.add(gtp_move)

            self.game.katrain.log(
                f"[SiegeStrategy:attack] {len(good_moves)} moves pass score filter out of {len(move_infos)} "
                f"(threshold={max_loss})",
                OUTPUT_DEBUG,
            )

        # --- スコア情報をdict化 ---
        score_by_gtp = {}
        if move_infos:
            for mi in move_infos:
                score_by_gtp[mi.get("move", "")] = mi.get("scoreLead", 0)

        # --- humanPolicy × proximity × instability で候補構築 ---
        has_filter = len(good_moves) > 0
        moves = []
        filtered_count = 0
        for x in range(bx):
            for y in range(by):
                idx = (by - y - 1) * bx + x
                if idx < len(human_policy) and human_policy[idx] > 0:
                    m = Move((x, y), player=self.cn.next_player)
                    if has_filter and m.gtp() not in good_moves:
                        filtered_count += 1
                        continue

                    hp_weight = human_policy[idx]

                    # ターゲットへの近接度
                    min_dist_sq = min((x - tx) ** 2 + (y - ty) ** 2 for tx, ty in target_coords)
                    proximity = math.exp(-0.5 * min_dist_sq / prox_var) if prox_var > 0 else 1.0

                    weight = hp_weight * proximity * target_instability
                    moves.append((m, weight))

        # passが候補に含まれるか確認
        pass_idx = bx * by
        if pass_idx < len(human_policy) and human_policy[pass_idx] > 0:
            if not has_filter or "pass" in good_moves:
                moves.append((Move(None, player=self.cn.next_player), human_policy[pass_idx]))

        self.game.katrain.log(
            f"[SiegeStrategy:attack] Targets: {len(targets)}, candidates: {len(moves)} ({filtered_count} filtered)",
            OUTPUT_DEBUG,
        )

        # フォールバック
        if not moves:
            self.game.katrain.log(f"[SiegeStrategy:attack] No valid moves within {max_loss}pt, playing best", OUTPUT_DEBUG)
            if best_gtp_by_score and best_gtp_by_score != "pass":
                return Move.from_gtp(best_gtp_by_score, player=self.cn.next_player), "Attack fallback: no moves within threshold."
            if move_infos:
                fb = move_infos[0].get("move", "pass")
                if fb == "pass":
                    return Move(None, player=self.cn.next_player), "Attack fallback: pass."
                return Move.from_gtp(fb, player=self.cn.next_player), "Attack fallback: best search move."
            return Move(None, player=self.cn.next_player), "Attack fallback: no moves."

        # --- pass処理（area scoring） ---
        if any(m.is_pass for m, _ in moves):
            if is_area_scoring:
                # ダメ詰めが score-neutral なので目数だけでは決められない
                # （_area_scoring_should_pass 参照）
                pass_mi = next((mi for mi in (move_infos or []) if mi.get("move") == "pass"), None)
                pass_loss = None
                if pass_mi is not None and best_score is not None:
                    pass_loss = player_sign * (best_score - pass_mi.get("scoreLead", best_score))
                if _area_scoring_should_pass(moves, pass_loss):
                    self.game.katrain.log(
                        f"[SiegeStrategy:attack] Area scoring: pass is top human move "
                        f"(loss={pass_loss:.2f}), forcing pass",
                        OUTPUT_DEBUG,
                    )
                    return Move(None, player=self.cn.next_player), "Area scoring: pass near-optimal, forcing pass."
                moves_no_pass = [(m, w) for m, w in moves if not m.is_pass]
                if moves_no_pass:
                    moves = moves_no_pass
                else:
                    if best_gtp_by_score and best_gtp_by_score != "pass":
                        return Move.from_gtp(best_gtp_by_score, player=self.cn.next_player), \
                            "Area scoring: playing best non-pass move."
                    return Move(None, player=self.cn.next_player), "Area scoring: no non-pass candidates."
            else:
                return Move(None, player=self.cn.next_player), "Pass is in candidates, forcing pass."

        # --- 安全弁: 最高重み候補のlossが閾値以上なら最善スコア手に強制切替 ---
        _SAFETY_LOSS_THRESHOLD = 4.0
        if moves and move_infos and best_gtp_by_score:
            top_move_candidate, _ = max(moves, key=lambda x: x[1])
            top_gtp = top_move_candidate.gtp()
            if top_gtp in score_by_gtp and top_gtp != best_gtp_by_score:
                top_loss = player_sign * (best_score - score_by_gtp[top_gtp])
                if top_loss >= _SAFETY_LOSS_THRESHOLD:
                    self.game.katrain.log(
                        f"[SiegeStrategy:attack] Safety valve: top weighted {top_gtp} "
                        f"loss={top_loss:.2f} >= {_SAFETY_LOSS_THRESHOLD}, "
                        f"forcing best-score move {best_gtp_by_score}",
                        OUTPUT_DEBUG,
                    )
                    if best_gtp_by_score == "pass":
                        return Move(None, player=self.cn.next_player), "Safety valve: best move is pass."
                    return Move.from_gtp(best_gtp_by_score, player=self.cn.next_player), (
                        f"Safety valve: top weighted {top_gtp} had loss={top_loss:.2f}, "
                        f"forced best-score move {best_gtp_by_score}."
                    )

        # --- エンドゲーム: 戦略重みを無視してtop humanPolicy ---
        endgame_threshold = 32 if (bx == 9 and by == 9) else math.ceil(bx * by * 0.5)
        current_move = self.cn.depth
        if current_move >= endgame_threshold:
            endgame_moves = []
            for x in range(bx):
                for y in range(by):
                    idx = (by - y - 1) * bx + x
                    if idx < len(human_policy) and human_policy[idx] > 0:
                        m = Move((x, y), player=self.cn.next_player)
                        if not has_filter or m.gtp() in good_moves:
                            endgame_moves.append((m, human_policy[idx]))
            if endgame_moves:
                top_move = max(endgame_moves, key=lambda x: x[1])
                self.game.katrain.log(
                    f"[SiegeStrategy:attack] Endgame: playing top humanPolicy move {top_move[0].gtp()}",
                    OUTPUT_DEBUG,
                )
                return top_move[0], f"Endgame: played top humanPolicy move {top_move[0].gtp()}."

        # --- タイブレーク ---
        _TIEBREAK_WEIGHT_RATIO = 1.05
        _TIEBREAK_SCORE_DIFF = 2.0
        top5 = sorted(moves, key=lambda x: -x[1])[:5]
        if len(top5) >= 2 and move_infos:
            _score_by_gtp_tb = {mi.get("move", ""): mi.get("scoreLead", 0) * player_sign for mi in move_infos}
            _visits_by_gtp = {mi.get("move", ""): mi.get("visits", 0) for mi in move_infos}
            top1_move, top1_w = top5[0]
            top2_move, top2_w = top5[1]
            top1_visits = _visits_by_gtp.get(top1_move.gtp(), 0)
            top2_visits = _visits_by_gtp.get(top2_move.gtp(), 0)
            is_policy_close = top2_w > 0 and top1_w / top2_w < _TIEBREAK_WEIGHT_RATIO
            is_visits_reversal = top2_visits > top1_visits * 2.0
            is_mcts_nonprefer = top1_visits > 0 and top2_visits >= top1_visits
            if is_policy_close or is_visits_reversal or is_mcts_nonprefer:
                s1 = _score_by_gtp_tb.get(top1_move.gtp())
                s2 = _score_by_gtp_tb.get(top2_move.gtp())
                if s1 is not None and s2 is not None and abs(s1 - s2) >= _TIEBREAK_SCORE_DIFF:
                    winner = top1_move if s1 > s2 else top2_move
                    loser = top2_move if s1 > s2 else top1_move
                    trigger = "policy" if is_policy_close else ("visits_reversal" if is_visits_reversal else "mcts_nonprefer")
                    self.game.katrain.log(
                        f"[SiegeStrategy:attack] Tiebreak({trigger}): {winner.gtp()} over {loser.gtp()} "
                        f"(score diff={abs(s1-s2):.1f}pt)",
                        OUTPUT_DEBUG,
                    )
                    return winner, (
                        f"Siege[attack] tiebreak({trigger}): played {winner.gtp()} (score diff={abs(s1-s2):.1f}pt). "
                        f"({filtered_count} filtered)"
                    )

        # --- デバッグ: 上位5手表示 ---
        top_str = "\n".join([f"#{i+1}: {m.gtp()} weight={w:.4f}" for i, (m, w) in enumerate(top5)])
        self.game.katrain.log(f"[SiegeStrategy:attack] Top 5:\n{top_str}", OUTPUT_DEBUG)

        # --- 重み付き選択 ---
        selected = weighted_selection_without_replacement(moves, 1)[0]
        aimove = selected[0]
        target_info = f"primary_size={len(targets[0][2])}" if targets else "pressure_mode"
        ai_thoughts = (
            f"Siege[attack]: {target_info}, {len(moves)} candidates within {max_loss}pt. "
            f"Selected {aimove.gtp()} (weight={selected[1]:.4f}). ({filtered_count} filtered)"
        )
        self.game.katrain.log(f"[SiegeStrategy:attack] Selected: {aimove.gtp()}", OUTPUT_DEBUG)
        return aimove, ai_thoughts

    def _generate_attack_fallback(self, candidate_moves, targets, max_loss, proximity_stddev):
        """攻撃フェーズ: ターゲットの大石群に近い手を重み付けして選択する。"""
        player_sign = 1 if self.cn.next_player == "B" else -1
        best_score = max(player_sign * mi["scoreLead"] for mi in candidate_moves)
        board_size = self.game.board_size
        prox_var = proximity_stddev ** 2

        policy = self.cn.policy
        policy_grid = var_to_grid(policy, board_size) if policy else None

        if targets:
            primary_target = targets[0]
            target_instability = primary_target[1]
            target_coords = primary_target[2]
            if len(targets) > 1:
                target_coords = target_coords | targets[1][2]
        else:
            target_instability = 0.5
            target_coords = set()
            for s in self.game.stones:
                if s.player != self.cn.next_player and s.coords:
                    target_coords.add(s.coords)
            if not target_coords:
                return Move.from_gtp(candidate_moves[0]["move"], player=self.cn.next_player), "Attack: no opponent stones."

        weighted_moves = []
        for mi in candidate_moves:
            gtp_move = mi.get("move", "")
            if gtp_move == "pass":
                continue

            score = mi.get("scoreLead", 0)
            loss = player_sign * (best_score - player_sign * score)

            if loss > max_loss:
                continue

            move = Move.from_gtp(gtp_move, player=self.cn.next_player)
            if move.coords is None:
                continue

            mx, my = move.coords

            if policy_grid:
                pol = policy_grid[my][mx]
            else:
                pol = mi.get("prior", 0.01)
            pol = max(pol, 1e-6)

            min_dist_sq = min((mx - tx) ** 2 + (my - ty) ** 2 for tx, ty in target_coords)
            proximity = math.exp(-0.5 * min_dist_sq / prox_var) if prox_var > 0 else 1.0

            weight = pol * proximity * target_instability
            weighted_moves.append((loss, weight, move))

        if not weighted_moves:
            self.game.katrain.log(f"[SiegeStrategy:attack] No valid moves within {max_loss}pt, playing best", OUTPUT_DEBUG)
            return Move.from_gtp(candidate_moves[0]["move"], player=self.cn.next_player), "Attack fallback: no moves within threshold."

        top5 = heapq.nlargest(5, weighted_moves, key=lambda t: t[1])
        self.game.katrain.log(f"[SiegeStrategy:attack] Targets: {len(targets)}, candidates: {len(weighted_moves)}", OUTPUT_DEBUG)
        self.game.katrain.log(f"[SiegeStrategy:attack] Top 5 weighted moves:", OUTPUT_DEBUG)
        for i, (l, w, m) in enumerate(top5):
            self.game.katrain.log(f"  #{i+1}: {m.gtp()} loss={l:.2f} weight={w:.4f}", OUTPUT_DEBUG)

        selected = weighted_selection_without_replacement(weighted_moves, 1)[0]
        aimove = selected[2]
        target_info = f"primary_size={len(targets[0][2])}" if targets else "pressure_mode"
        ai_thoughts = (
            f"Siege[attack]: {target_info}, {len(weighted_moves)} candidates within {max_loss}pt. "
            f"Selected {aimove.gtp()} (loss={selected[0]:.1f}, weight={selected[1]:.4f})."
        )
        self.game.katrain.log(f"[SiegeStrategy:attack] Selected: {aimove.gtp()} loss={selected[0]:.2f}", OUTPUT_DEBUG)
        return aimove, ai_thoughts


def hunt_default_focus_stddev(board_x: int) -> float:
    """hunt_focus_stddev のコード既定値（盤サイズ別）。

    ai:hunt は config.json に常にキーがあるので使われないが、ai:hunt_diverge のセクションにはキーが
    無い＝一致率低減版の注意フォーカスはこの値で動く（13路以下 5.0 / 19路 7.0・GUI に項目なし）。
    コード側の盤別既定で実際に効いているのはこれだけ。
    """
    return 5.0 if board_x <= 13 else 7.0


@register_strategy(AI_HUNT)
class HuntStrategy(AIStrategy):
    """狩猟戦略 — 弱い石群を見つけて集中攻撃する"""

    def _try_tiebreak(self, top5, move_infos, player_sign, filtered_count, top_str):
        """タイブレーク判定。発動した場合は (Move, ai_thoughts) を返し、しなければ None を返す。"""
        _TIEBREAK_WEIGHT_RATIO = 1.05
        _TIEBREAK_VISITS_REVERSAL_RATIO = 2.0
        _TIEBREAK_SCORE_DIFF = 2.0
        if len(top5) >= 2 and move_infos:
            _score_by_gtp = {mi.get("move", ""): mi.get("scoreLead", 0) * player_sign for mi in move_infos}
            _visits_by_gtp = {mi.get("move", ""): mi.get("visits", 0) for mi in move_infos}
            top1_move, top1_w = top5[0]
            top2_move, top2_w = top5[1]
            top1_visits = _visits_by_gtp.get(top1_move.gtp(), 0)
            top2_visits = _visits_by_gtp.get(top2_move.gtp(), 0)
            is_policy_close = top2_w > 0 and top1_w / top2_w < _TIEBREAK_WEIGHT_RATIO
            is_visits_reversal = top2_visits > top1_visits * _TIEBREAK_VISITS_REVERSAL_RATIO
            is_mcts_nonprefer = top1_visits > 0 and top2_visits >= top1_visits
            if is_policy_close or is_visits_reversal or is_mcts_nonprefer:
                s1 = _score_by_gtp.get(top1_move.gtp())
                s2 = _score_by_gtp.get(top2_move.gtp())
                if s1 is not None and s2 is not None and abs(s1 - s2) >= _TIEBREAK_SCORE_DIFF:
                    winner = top1_move if s1 > s2 else top2_move
                    loser = top2_move if s1 > s2 else top1_move
                    trigger = "policy" if is_policy_close else ("visits_reversal" if is_visits_reversal else "mcts_nonprefer")
                    self.game.katrain.log(
                        f"[{self.__class__.__name__}] Tiebreak({trigger}): {winner.gtp()} over {loser.gtp()} "
                        f"(score diff={abs(s1-s2):.1f}pt, "
                        f"policy_ratio={top1_w/top2_w:.3f}, visits={top1_visits}/{top2_visits})",
                        OUTPUT_DEBUG,
                    )
                    return winner, (
                        f"\n{top_str}\n\nScore tiebreak({trigger}): played {winner.gtp()} "
                        f"(score diff={abs(s1-s2):.1f}pt). ({filtered_count} filtered)"
                    )
        return None

    def _select_final_move(self, moves, phase_name, move_infos, best_score,
                           best_gtp_by_score, player_sign, hunt_max_loss,
                           filtered_count, top_str, human_policy):
        """最終的な手の選択。子クラスでオーバーライド可能。"""
        hunt_invasion_temperature = self.settings.get("hunt_invasion_temperature", 1.5)

        # 重み付き選択（Invadeフェーズは温度で分布を平坦化）
        if phase_name == "Invade" and hunt_invasion_temperature != 1.0:
            inv_temp = 1.0 / hunt_invasion_temperature
            temp_moves = [(m, w ** inv_temp) for m, w in moves]
            selected = weighted_selection_without_replacement(temp_moves, 1)[0]
            # 温度選択後の安全チェック
            if move_infos and best_gtp_by_score:
                _sel_gtp = selected[0].gtp()
                _pt_score_map = {mi.get("move", ""): mi.get("scoreLead", 0) for mi in move_infos}
                if _sel_gtp in _pt_score_map and _sel_gtp != best_gtp_by_score:
                    _sel_loss = player_sign * (best_score - _pt_score_map[_sel_gtp])
                    if _sel_loss >= hunt_max_loss:
                        _top_w_move = max(moves, key=lambda x: x[1])[0]
                        self.game.katrain.log(
                            f"[{self.__class__.__name__}] Post-temp safety: {_sel_gtp} loss={_sel_loss:.2f} >= {hunt_max_loss}, "
                            f"fallback to top weighted {_top_w_move.gtp()}",
                            OUTPUT_DEBUG,
                        )
                        selected = (_top_w_move, 0)
        else:
            selected = weighted_selection_without_replacement(moves, 1)[0]
        move = selected[0]
        self.game.katrain.log(f"[{self.__class__.__name__}] Selected: {move.gtp()} ({phase_name})", OUTPUT_DEBUG)

        ai_thoughts = (
            f"\n{top_str}\n\n{phase_name}: played {move.gtp()} "
            f"({filtered_count} bad moves filtered)"
        )
        return move, ai_thoughts

    def generate_move(self) -> Tuple[Move, str]:
        board_size = self.game.board_size
        bx, by = board_size

        # 9路非対応
        if bx == 9 and by == 9:
            self.game.katrain.log(
                "[HuntStrategy] Not supported on 9x9, playing as default",
                OUTPUT_DEBUG,
            )
            return Move(None, player=self.cn.next_player), "Hunt not supported on 9x9."

        # 既定値は盤サイズ共通（＝同梱 config.json の値）。ai:hunt の config には全キーがあるので、ここに盤別の
        # 既定を書いても使われない（2026-09-18 まで 13路用 4.0/4/2.5/6.0/5.0 を持っていたが一度も効いていなかった）。
        # 例外は注意フォーカス: ai:hunt_diverge にはキーが無く、盤別の既定がそのまま実効値（hunt_default_focus_stddev）
        hunt_max_loss = self.settings.get("hunt_max_loss", 6.0)
        hunt_min_group_size = self.settings.get("hunt_min_group_size", 5)
        hunt_proximity_stddev = self.settings.get("hunt_proximity_stddev", 3.0)
        hunt_instability_min = self.settings.get("hunt_instability_min", 0.3)
        hunt_invasion_max_loss = self.settings.get("hunt_invasion_max_loss", 8.0)
        hunt_invasion_min = self.settings.get("hunt_invasion_min", 0.2)
        hunt_invasion_max = self.settings.get("hunt_invasion_max", 0.7)
        hunt_invasion_prox_stddev = self.settings.get("hunt_invasion_proximity_stddev", 3.0)
        hunt_invasion_temperature = self.settings.get("hunt_invasion_temperature", 1.5)
        hunt_focus_stddev = self.settings.get("hunt_focus_stddev", hunt_default_focus_stddev(bx))
        hunt_pursue_enabled = self.settings.get("hunt_pursue_enabled", True)
        hunt_pursue_proximity = self.settings.get("hunt_pursue_proximity", 2)
        hunt_pursue_min_liberties = self.settings.get("hunt_pursue_min_liberties", 3)
        hunt_pursue_ownership_threshold = self.settings.get("hunt_pursue_ownership_threshold", 0.85)

        # スコア適応型損失制御の定数
        _LOSING_THRESHOLD = -6.0  # この値未満で劣勢と判定
        _LOSING_MAX_LOSS = 4.0    # 劣勢時の損失上限
        _WINNING_THRESHOLD = 15.0   # この値超で勝勢と判定
        _WINNING_SUPPRESS_FACTOR = 0.3  # 最善手のweight抑制係数
        hunt_winning_suppress = self.settings.get("hunt_winning_suppress_enabled", False)
        hunt_dead_stone_avoid = self.settings.get("hunt_dead_stone_avoid_enabled", True)

        self.game.katrain.log(
            f"[HuntStrategy] Starting move generation "
            f"(max_loss={hunt_max_loss}, min_group={hunt_min_group_size}, "
            f"prox_stddev={hunt_proximity_stddev}, instability_min={hunt_instability_min}, "
            f"inv_max_loss={hunt_invasion_max_loss}, inv_min={hunt_invasion_min}, "
            f"inv_max={hunt_invasion_max}, inv_prox_stddev={hunt_invasion_prox_stddev}, "
            f"inv_temperature={hunt_invasion_temperature}, focus_stddev={hunt_focus_stddev}, "
            f"pursue_enabled={hunt_pursue_enabled})",
            OUTPUT_DEBUG,
        )

        # 標準解析を待つ（ownership取得のため）
        self.wait_for_analysis()

        # --- Stage 1: humanSLProfile付きクエリ（9段固定） ---
        human_profile = "rank_9d"
        override_settings = {
            "humanSLProfile": human_profile,
            "ignorePreRootHistory": False,
        }
        self.game.katrain.log(
            f"[HuntStrategy] Stage 1: requesting humanSL analysis ({human_profile})",
            OUTPUT_DEBUG,
        )

        analysis = None
        error = False

        def set_analysis(a, partial_result):
            nonlocal analysis
            if not partial_result:
                analysis = a

        def set_error(a):
            nonlocal error
            error = True
            self.game.katrain.log(f"[HuntStrategy] Error in Stage 1: {a}", OUTPUT_ERROR)

        engine = self.game.engines[self.cn.player]
        engine.request_analysis(
            self.cn,
            callback=set_analysis,
            error_callback=set_error,
            priority=PRIORITY_EXTRA_AI_QUERY,
            include_policy=True,
            extra_settings=override_settings,
        )

        while not (error or analysis):
            self.raise_if_discarded()
            time.sleep(0.01)
            engine.check_alive(exception_if_dead=True)

        if error or not analysis or "humanPolicy" not in analysis:
            self.game.katrain.log("[HuntStrategy] Stage 1 failed, passing", OUTPUT_DEBUG)
            return Move(None, player=self.cn.next_player), "Stage 1 failed."

        human_policy = analysis["humanPolicy"]

        # --- Stage 2: クリーンクエリ（正確なスコア取得） ---
        clean_override_settings = {
            "ignorePreRootHistory": False,
            "wideRootNoise": 0.0,
        }
        clean_analysis = None
        clean_error = False

        def set_clean_analysis(a, partial_result):
            nonlocal clean_analysis
            if not partial_result:
                clean_analysis = a

        def set_clean_error(a):
            nonlocal clean_error
            clean_error = True
            self.game.katrain.log(f"[HuntStrategy] Error in Stage 2: {a}", OUTPUT_ERROR)

        self.game.katrain.log("[HuntStrategy] Stage 2: requesting clean analysis", OUTPUT_DEBUG)
        engine.request_analysis(
            self.cn,
            callback=set_clean_analysis,
            error_callback=set_clean_error,
            priority=PRIORITY_EXTRA_AI_QUERY,
            include_policy=False,
            extra_settings=clean_override_settings,
        )

        while not (clean_error or clean_analysis):
            self.raise_if_discarded()
            time.sleep(0.01)
            engine.check_alive(exception_if_dead=True)

        if clean_analysis and not clean_error:
            move_infos = clean_analysis.get("moveInfos", [])
            self.game.katrain.log(
                f"[HuntStrategy] Using clean moveInfos ({len(move_infos)} moves)", OUTPUT_DEBUG
            )
        else:
            move_infos = analysis.get("moveInfos", [])
            self.game.katrain.log("[HuntStrategy] Clean query failed, using biased moveInfos", OUTPUT_DEBUG)

        # --- 基本情報 ---
        _ruleset = self.cn.ruleset
        _rules = KataGoEngine.get_rules(_ruleset)
        is_area_scoring = (
            (isinstance(_rules, str) and _rules.lower() in ["chinese", "aga", "tromp-taylor", "new zealand", "stone_scoring"])
            or (isinstance(_rules, dict) and _rules.get("scoring", "").lower() == "area")
        )

        player_sign = 1 if self.cn.next_player == "B" else -1
        current_move = self.cn.depth

        good_moves = set()
        best_gtp_by_score = None
        best_score = None

        if move_infos:
            best_score = max(mi.get("scoreLead", 0) * player_sign for mi in move_infos) / player_sign
            best_gtp_by_score = max(
                move_infos, key=lambda mi: mi.get("scoreLead", 0) * player_sign
            ).get("move", "")

            if best_gtp_by_score == "pass":
                self.game.katrain.log("[HuntStrategy] Best move is pass, forcing pass", OUTPUT_DEBUG)
                return Move(None, player=self.cn.next_player), "Best move is pass, forcing pass."

            # --- 劣勢時の損失制限 ---
            score_lead = best_score * player_sign  # 正=自分が有利, 負=自分が不利
            if score_lead < _LOSING_THRESHOLD:
                original_hunt_max_loss = hunt_max_loss
                original_invasion_max_loss = hunt_invasion_max_loss
                hunt_max_loss = min(hunt_max_loss, _LOSING_MAX_LOSS)
                hunt_invasion_max_loss = min(hunt_invasion_max_loss, _LOSING_MAX_LOSS)
                self.game.katrain.log(
                    f"[HuntStrategy] Losing restrict: score_lead={score_lead:.1f}, "
                    f"max_loss {original_hunt_max_loss} -> {hunt_max_loss}, "
                    f"invasion_max_loss {original_invasion_max_loss} -> {hunt_invasion_max_loss}",
                    OUTPUT_DEBUG,
                )

            # --- 悪手フィルタ（hunt_max_loss 統一閾値） ---
            self.game.katrain.log(
                f"[HuntStrategy] Move {current_move}: threshold={hunt_max_loss}, best_score={best_score:.1f}",
                OUTPUT_DEBUG,
            )

            for mi in move_infos:
                gtp_move = mi.get("move", "")
                score = mi.get("scoreLead", 0)
                loss = player_sign * (best_score - score)
                if loss <= hunt_max_loss:
                    good_moves.add(gtp_move)

            total_candidates = len([mi for mi in move_infos if mi.get("move", "") != "pass"])
            self.game.katrain.log(
                f"[HuntStrategy] {len(good_moves)} moves pass score filter out of {total_candidates} "
                f"(threshold={hunt_max_loss})",
                OUTPUT_DEBUG,
            )

            # 段階的緩和
            if not good_moves:
                original_threshold = hunt_max_loss
                for relaxed in [hunt_max_loss * 1.5, hunt_max_loss * 2.0, 9.0]:
                    for mi in move_infos:
                        gtp_move = mi.get("move", "")
                        score = mi.get("scoreLead", 0)
                        loss = player_sign * (best_score - score)
                        if loss <= relaxed:
                            good_moves.add(gtp_move)
                    if good_moves:
                        self.game.katrain.log(
                            f"[HuntStrategy] Filter relaxed: threshold {original_threshold} -> {relaxed:.1f}, "
                            f"found {len(good_moves)} moves",
                            OUTPUT_DEBUG,
                        )
                        break

            # 最終フォールバック
            if not good_moves and best_gtp_by_score:
                good_moves.add(best_gtp_by_score)
                self.game.katrain.log(
                    f"[HuntStrategy] Filter failsafe: forcing best-score move {best_gtp_by_score}",
                    OUTPUT_DEBUG,
                )
                if best_gtp_by_score == "pass":
                    return Move(None, player=self.cn.next_player), "Filter failsafe: best move is pass."
                return Move.from_gtp(best_gtp_by_score, player=self.cn.next_player), (
                    f"Filter failsafe: no moves within cap, forced {best_gtp_by_score}."
                )

            # --- 安全弁クロスバリデーション用ヘルパー ---
            def _safety_valve_cross_check(forced_gtp, candidate_gtp, p_sign, label="v1"):
                _CROSS_CHECK_MAX_LOSS = 2.0
                _reg_moves = self.cn.analysis.get("moves", {})
                _reg_forced = _reg_moves.get(forced_gtp)
                _reg_candidate = _reg_moves.get(candidate_gtp)
                if _reg_forced is None:
                    self.game.katrain.log(
                        f"[HuntStrategy] Safety {label}: {forced_gtp} not in regular analysis, skipping force",
                        OUTPUT_DEBUG,
                    )
                    return False
                if _reg_candidate is None:
                    return True
                reg_forced_score = _reg_forced.get("scoreLead", 0)
                reg_cand_score = _reg_candidate.get("scoreLead", 0)
                reg_loss = p_sign * (reg_cand_score - reg_forced_score)
                if reg_loss > _CROSS_CHECK_MAX_LOSS:
                    self.game.katrain.log(
                        f"[HuntStrategy] Safety {label} cross-check FAILED: "
                        f"{forced_gtp} loses {reg_loss:.2f}pt vs {candidate_gtp} in regular analysis",
                        OUTPUT_DEBUG,
                    )
                    return False
                return True

            # 安全弁v1
            _SAFETY_LOSS_THRESHOLD = 4.0
            max_visit_mi = max(move_infos, key=lambda mi: mi.get("visits", 0))
            max_visit_gtp = max_visit_mi.get("move", "")
            max_visit_score = max_visit_mi.get("scoreLead", 0)
            max_visit_loss = player_sign * (best_score - max_visit_score)
            if max_visit_loss >= _SAFETY_LOSS_THRESHOLD and best_gtp_by_score and best_gtp_by_score != max_visit_gtp:
                if _safety_valve_cross_check(best_gtp_by_score, max_visit_gtp, player_sign, "v1"):
                    self.game.katrain.log(
                        f"[HuntStrategy] Safety valve: max-visit move {max_visit_gtp} "
                        f"loss={max_visit_loss:.2f} >= {_SAFETY_LOSS_THRESHOLD}, "
                        f"forcing best-score move {best_gtp_by_score}",
                        OUTPUT_DEBUG,
                    )
                    if best_gtp_by_score == "pass":
                        return Move(None, player=self.cn.next_player), "Safety valve: best move is pass."
                    return Move.from_gtp(best_gtp_by_score, player=self.cn.next_player), (
                        f"Safety valve: max-visit {max_visit_gtp} had loss={max_visit_loss:.2f}, "
                        f"forced best-score move {best_gtp_by_score}."
                    )

        # --- ターゲット検出 ---
        targets = find_targets(self.game, self.cn, hunt_min_group_size, hunt_instability_min)
        has_group_targets = len(targets) > 0

        # --- 攻め合い追撃判定 ---
        if hunt_pursue_enabled and not has_group_targets:
            if bx >= 19 and by >= 19:
                _endgame_threshold = int(self.settings.get("hunt_endgame_move", 200))
            else:
                _endgame_threshold = math.ceil(bx * by * 0.5)

            if current_move < _endgame_threshold:
                prev_node = self.cn.parent
                prev_prev_node = prev_node.parent if prev_node else None
                prev_targets = getattr(prev_prev_node, "hunt_previous_targets", None) if prev_prev_node else None

                if prev_targets and self.cn.move and self.cn.move.coords:
                    opponent_move_coords = self.cn.move.coords

                    current_opponent_coords = set()
                    for s in self.game.stones:
                        if s.player != self.cn.next_player and s.coords:
                            current_opponent_coords.add(s.coords)

                    _ownership = self.cn.ownership
                    _ownership_grid = var_to_grid(_ownership, board_size) if _ownership else None

                    pursuit_results = evaluate_pursuit_targets(
                        previous_targets=prev_targets,
                        opponent_move_coords=opponent_move_coords,
                        current_opponent_coords=current_opponent_coords,
                        board=self.game.board,
                        board_size=board_size,
                        ownership_grid=_ownership_grid,
                        player_sign=player_sign,
                        pursue_proximity=hunt_pursue_proximity,
                        pursue_min_liberties=hunt_pursue_min_liberties,
                        pursue_ownership_threshold=hunt_pursue_ownership_threshold,
                    )

                    if pursuit_results:
                        for score, instab, group in pursuit_results:
                            targets.append((score, instab, group))
                            liberties = count_group_liberties(self.game.board, group, board_size)
                            if _ownership_grid:
                                avg_own = sum(_ownership_grid[y][x] for x, y in group) / len(group)
                            else:
                                avg_own = 0.0
                            self.game.katrain.log(
                                f"[HuntStrategy] Pursue: opponent played "
                                f"[{Move(opponent_move_coords, player=self.cn.next_player).gtp()}] "
                                f"near previous target (size={len(group)}, liberties={liberties}, "
                                f"ownership={abs(avg_own):.2f}) → re-targeting",
                                OUTPUT_DEBUG,
                            )
                        targets.sort(key=lambda t: t[0], reverse=True)
                        has_group_targets = True
                    else:
                        for prev_target in prev_targets:
                            prev_coords = set(tuple(c) for c in prev_target["coords"])
                            ox, oy = opponent_move_coords
                            min_dist = min(
                                (max(abs(ox - cx), abs(oy - cy)) for cx, cy in prev_coords),
                                default=999,
                            )
                            if min_dist <= hunt_pursue_proximity:
                                self.game.katrain.log(
                                    f"[HuntStrategy] Pursue: opponent played "
                                    f"[{Move(opponent_move_coords, player=self.cn.next_player).gtp()}] "
                                    f"near previous target but stones confirmed dead → no pursuit",
                                    OUTPUT_DEBUG,
                                )

        # --- 侵入対象の検出（ownershipベース） ---
        # player_sign は 3585行付近で定義済み (1=Black, -1=White)
        invasion_coords = set()
        opp_strength_map = {}
        ownership = self.cn.ownership
        if ownership:
            ownership_grid = var_to_grid(ownership, board_size)
            for ix in range(bx):
                for iy in range(by):
                    own_val = ownership_grid[iy][ix] * player_sign
                    opp_strength = max(0.0, -own_val)
                    if hunt_invasion_min <= opp_strength <= hunt_invasion_max:
                        invasion_coords.add((ix, iy))
                        opp_strength_map[(ix, iy)] = opp_strength

        has_invasion = len(invasion_coords) > 0

        # グループターゲット座標の構築
        group_coords = set()
        target_instability = 0.0
        if has_group_targets:
            primary_target = targets[0]
            target_instability = primary_target[1]
            group_coords = set(primary_target[2])
            if len(targets) > 1:
                group_coords = group_coords | targets[1][2]

        # 統合ターゲット
        all_target_coords = invasion_coords | group_coords
        has_targets = len(all_target_coords) > 0

        # --- 注意フォーカスアンカーの算出 ---
        _FOCUS_FLOOR = 0.05
        focus_var = hunt_focus_stddev ** 2
        focus_anchors = []  # list of (x, y) anchor points

        if has_targets and hunt_focus_stddev > 0 and focus_var > 0:
            # (1) 直前着手の座標を取得
            if self.cn.move and self.cn.move.coords:
                focus_anchors.append(self.cn.move.coords)

            # (2) 最も不安定なターゲットの重心を取得
            if has_group_targets:
                primary_coords = targets[0][2]  # set of (x, y)
                if primary_coords:
                    uc_x = sum(c[0] for c in primary_coords) / len(primary_coords)
                    uc_y = sum(c[1] for c in primary_coords) / len(primary_coords)
                    focus_anchors.append((uc_x, uc_y))
            else:
                # Invadeフェーズ: opp_strength_mapで最大強度の侵入座標
                if opp_strength_map:
                    max_coord = max(opp_strength_map, key=opp_strength_map.get)
                    focus_anchors.append((float(max_coord[0]), float(max_coord[1])))

            if focus_anchors:
                anchor_strs = []
                for i, (ax, ay) in enumerate(focus_anchors):
                    if i == 0 and self.cn.move and self.cn.move.coords:
                        anchor_strs.append(f"last_move({Move(self.cn.move.coords, player=self.cn.next_player).gtp()})")
                    else:
                        anchor_strs.append(
                            f"unstable({'group' if has_group_targets else 'invasion'}"
                            f"({ax:.0f},{ay:.0f}))"
                        )
                self.game.katrain.log(
                    f"[HuntStrategy] Focus: anchors=[{','.join(anchor_strs)}] "
                    f"stddev={hunt_focus_stddev}",
                    OUTPUT_DEBUG,
                )

        # フェーズ判定とログ
        if has_group_targets:
            phase_name = "Hunt"
            self.game.katrain.log(
                f"[HuntStrategy] Phase: Hunt (invasion_targets={len(invasion_coords)}, "
                f"group_targets={len(targets)}, primary: size={len(targets[0][2])}, "
                f"instability={target_instability:.2f})",
                OUTPUT_DEBUG,
            )
        elif has_invasion:
            phase_name = "Invade"
            self.game.katrain.log(
                f"[HuntStrategy] Phase: Invade (invasion_targets={len(invasion_coords)}, "
                f"no group targets)",
                OUTPUT_DEBUG,
            )
        else:
            phase_name = "Hunt(9-dan)"
            self.game.katrain.log(
                "[HuntStrategy] Phase: No targets and no invasion, playing as 9-dan",
                OUTPUT_DEBUG,
            )

        # --- 侵入フェーズ時は悪手フィルタを再計算 ---
        if not has_group_targets and has_invasion and hunt_invasion_max_loss != hunt_max_loss:
            good_moves = set()
            for mi in move_infos:
                gtp_move = mi.get("move", "")
                score = mi.get("scoreLead", 0)
                loss = player_sign * (best_score - score)
                if loss <= hunt_invasion_max_loss:
                    good_moves.add(gtp_move)
            total_candidates = len([mi for mi in move_infos if mi.get("move", "") != "pass"])
            self.game.katrain.log(
                f"[HuntStrategy] Invasion filter: {len(good_moves)} moves pass score filter "
                f"out of {total_candidates} (threshold={hunt_invasion_max_loss})",
                OUTPUT_DEBUG,
            )
            # 段階的緩和
            if not good_moves:
                for relaxed in [hunt_invasion_max_loss * 1.5, hunt_invasion_max_loss * 2.0, 9.0]:
                    for mi in move_infos:
                        gtp_move = mi.get("move", "")
                        score = mi.get("scoreLead", 0)
                        loss = player_sign * (best_score - score)
                        if loss <= relaxed:
                            good_moves.add(gtp_move)
                    if good_moves:
                        self.game.katrain.log(
                            f"[HuntStrategy] Invasion filter relaxed: "
                            f"threshold {hunt_invasion_max_loss} -> {relaxed:.1f}, "
                            f"found {len(good_moves)} moves",
                            OUTPUT_DEBUG,
                        )
                        break
            # 最終フォールバック
            if not good_moves and best_gtp_by_score:
                good_moves.add(best_gtp_by_score)

        # --- humanPolicy × proximity × intensity × territory_avoid で候補構築 ---
        prox_var = hunt_proximity_stddev ** 2
        inv_prox_var = hunt_invasion_prox_stddev ** 2
        has_ownership_grid = bool(ownership)
        moves = []
        filtered_count = 0
        has_filter = len(good_moves) > 0

        for x in range(bx):
            for y in range(by):
                idx = (by - y - 1) * bx + x
                if idx < len(human_policy) and human_policy[idx] > 0:
                    m = Move((x, y), player=self.cn.next_player)
                    if has_filter and m.gtp() not in good_moves:
                        filtered_count += 1
                    else:
                        hp_weight = human_policy[idx]

                        # 自陣回避ペナルティ: 自分の地ほど重みを下げる
                        if has_ownership_grid:
                            own_val = ownership_grid[y][x] * player_sign
                            territory_avoid = max(0.1, 1.0 - max(0.0, own_val))
                        else:
                            territory_avoid = 1.0

                        if has_targets:
                            # 最近接ターゲット座標を探し、由来で stddev を切替
                            min_dist_sq = float("inf")
                            nearest_type = None
                            nearest_coord = None
                            for tx, ty in all_target_coords:
                                dist_sq = (x - tx) ** 2 + (y - ty) ** 2
                                if dist_sq < min_dist_sq:
                                    min_dist_sq = dist_sq
                                    nearest_coord = (tx, ty)
                                    nearest_type = "group" if (tx, ty) in group_coords else "invasion"

                            if nearest_type == "group":
                                proximity = math.exp(-0.5 * min_dist_sq / prox_var)
                                intensity = target_instability
                            else:
                                proximity = math.exp(-0.5 * min_dist_sq / inv_prox_var)
                                intensity = opp_strength_map.get(nearest_coord, 0.3)

                            combined = hp_weight * proximity * intensity * territory_avoid
                        else:
                            combined = hp_weight * territory_avoid

                        # 注意フォーカスペナルティ（どちらかのアンカーに近ければOK）
                        if focus_anchors:
                            best_penalty = _FOCUS_FLOOR
                            for ax, ay in focus_anchors:
                                dist_sq = (x - ax) ** 2 + (y - ay) ** 2
                                penalty = math.exp(-0.5 * dist_sq / focus_var)
                                if penalty > best_penalty:
                                    best_penalty = penalty
                            combined *= best_penalty

                        moves.append((m, combined))

        # パス候補
        if len(human_policy) > bx * by and human_policy[-1] > 0:
            if not has_filter or "pass" in good_moves:
                moves.append((Move(None, player=self.cn.next_player), human_policy[-1]))

        self.game.katrain.log(
            f"[HuntStrategy] {len(moves)} candidate moves ({filtered_count} filtered)",
            OUTPUT_DEBUG,
        )

        # --- 死石周辺の無駄手抑制 (Dead Stone Avoidance) ---
        if hunt_dead_stone_avoid and moves and move_infos and self.cn.ownership:
            _ownership_grid_dsa = var_to_grid(self.cn.ownership, board_size)
            _own_stone_coords_dsa = {
                s.coords for s in self.game.stones
                if s.player == self.cn.next_player and s.coords
            }
            _score_by_gtp_dsa = {mi.get("move", ""): mi.get("scoreLead", 0) for mi in move_infos}
            _penalized_count = 0
            _evaluated_count = 0
            for i, (m, w) in enumerate(moves):
                gtp = m.gtp()
                if gtp not in _score_by_gtp_dsa or best_score is None:
                    continue
                _evaluated_count += 1
                loss_m = player_sign * (best_score - _score_by_gtp_dsa[gtp])
                if is_dead_zone_move(
                    move_coords=m.coords,
                    ownership_grid=_ownership_grid_dsa,
                    own_stone_coords=_own_stone_coords_dsa,
                    player_sign=player_sign,
                    loss=loss_m,
                    board_size=board_size,
                ):
                    own_val = (
                        _ownership_grid_dsa[m.coords[1]][m.coords[0]] * player_sign
                        if m.coords else 0.0
                    )
                    new_w = w * _DEAD_WEIGHT_FACTOR
                    moves[i] = (m, new_w)
                    _penalized_count += 1
                    self.game.katrain.log(
                        f"[HuntStrategy] Dead stone avoid: {gtp} "
                        f"(own={own_val:.2f}, loss={loss_m:.2f}) "
                        f"weight {w:.4f} -> {new_w:.4f}",
                        OUTPUT_DEBUG,
                    )
            if _penalized_count > 0:
                self.game.katrain.log(
                    f"[HuntStrategy] Dead stone avoid: {_penalized_count} moves penalized "
                    f"(evaluated {_evaluated_count}/{len(moves)} candidates)",
                    OUTPUT_DEBUG,
                )
        elif hunt_dead_stone_avoid and (not self.cn.ownership or not move_infos):
            self.game.katrain.log(
                "[HuntStrategy] Dead stone avoid: skipped (no ownership/move_infos data)",
                OUTPUT_DEBUG,
            )

        # --- 勝勢時の最善手weight抑制 ---
        if hunt_winning_suppress and moves and best_gtp_by_score and best_score is not None:
            score_lead_for_suppress = best_score * player_sign
            if score_lead_for_suppress > _WINNING_THRESHOLD:
                for i, (m, w) in enumerate(moves):
                    if m.gtp() == best_gtp_by_score:
                        original_w = w
                        suppressed_w = w * _WINNING_SUPPRESS_FACTOR
                        moves[i] = (m, suppressed_w)
                        self.game.katrain.log(
                            f"[HuntStrategy] Winning suppress: score_lead={score_lead_for_suppress:.1f}, "
                            f"best_move={best_gtp_by_score} weight {original_w:.4f} -> {suppressed_w:.4f}",
                            OUTPUT_DEBUG,
                        )
                        break

        # 安全弁v2
        _SAFETY_LOSS_THRESHOLD = 4.0
        if moves and move_infos and best_gtp_by_score:
            _score_by_gtp_v2 = {mi.get("move", ""): mi.get("scoreLead", 0) for mi in move_infos}
            top_move_v2, _ = max(moves, key=lambda x: x[1])
            top_gtp_v2 = top_move_v2.gtp()
            if top_gtp_v2 in _score_by_gtp_v2 and top_gtp_v2 != best_gtp_by_score:
                top_loss_v2 = player_sign * (best_score - _score_by_gtp_v2[top_gtp_v2])
                self.game.katrain.log(
                    f"[HuntStrategy] Safety v2: top weighted move {top_gtp_v2} loss={top_loss_v2:.2f}",
                    OUTPUT_DEBUG,
                )
                if top_loss_v2 >= _SAFETY_LOSS_THRESHOLD:
                    if _safety_valve_cross_check(best_gtp_by_score, top_gtp_v2, player_sign, "v2"):
                        self.game.katrain.log(
                            f"[HuntStrategy] Safety valve v2: top weighted {top_gtp_v2} "
                            f"loss={top_loss_v2:.2f} >= {_SAFETY_LOSS_THRESHOLD}, "
                            f"forcing best-score move {best_gtp_by_score}",
                            OUTPUT_DEBUG,
                        )
                        if best_gtp_by_score == "pass":
                            return Move(None, player=self.cn.next_player), "Safety valve v2: best move is pass."
                        return Move.from_gtp(best_gtp_by_score, player=self.cn.next_player), (
                            f"Safety valve v2: top weighted {top_gtp_v2} had loss={top_loss_v2:.2f}, "
                            f"forced best-score move {best_gtp_by_score}."
                        )

        # 全手フィルタ時のフォールバック
        if not moves:
            self.game.katrain.log("[HuntStrategy] All moves filtered, using best search move", OUTPUT_DEBUG)
            if move_infos:
                best_gtp = best_gtp_by_score if best_gtp_by_score else move_infos[0].get("move", "pass")
                if best_gtp == "pass":
                    return Move(None, player=self.cn.next_player), "All moves filtered, playing best move."
                return Move.from_gtp(best_gtp, player=self.cn.next_player), "All moves filtered, playing best move."
            return Move(None, player=self.cn.next_player), "No valid moves found."

        # パス処理
        if any(m.is_pass for m, _ in moves):
            if is_area_scoring:
                # ダメ詰めが score-neutral なので目数だけでは決められない
                # （_area_scoring_should_pass 参照）
                pass_mi = next((mi for mi in (move_infos or []) if mi.get("move") == "pass"), None)
                pass_loss = None
                if pass_mi is not None:
                    pass_loss = player_sign * (best_score - pass_mi.get("scoreLead", best_score))
                if _area_scoring_should_pass(moves, pass_loss):
                    self.game.katrain.log(
                        f"[HuntStrategy] Area scoring: pass is top human move "
                        f"(loss={pass_loss:.2f}), forcing pass",
                        OUTPUT_DEBUG,
                    )
                    return Move(None, player=self.cn.next_player), "Area scoring: pass near-optimal, forcing pass."
                moves_without_pass = [(m, w) for m, w in moves if not m.is_pass]
                if moves_without_pass:
                    moves = moves_without_pass
                    self.game.katrain.log("[HuntStrategy] Area scoring: pass removed from candidates", OUTPUT_DEBUG)
                else:
                    if best_gtp_by_score and best_gtp_by_score != "pass":
                        return Move.from_gtp(best_gtp_by_score, player=self.cn.next_player), \
                            "Area scoring: playing best non-pass move."
                    return Move(None, player=self.cn.next_player), "Area scoring: no non-pass candidates."
            else:
                self.game.katrain.log("[HuntStrategy] Pass is among candidates, forcing pass", OUTPUT_DEBUG)
                return Move(None, player=self.cn.next_player), "Pass is in candidates, forcing pass."

        # エンドゲーム: humanPolicy最上位手（ターゲット重み無視）
        if bx >= 19 and by >= 19:
            endgame_threshold = int(self.settings.get("hunt_endgame_move", 200))
        else:
            endgame_threshold = math.ceil(bx * by * 0.5)
        if current_move >= endgame_threshold:
            endgame_moves = []
            for x in range(bx):
                for y in range(by):
                    idx = (by - y - 1) * bx + x
                    if idx < len(human_policy) and human_policy[idx] > 0:
                        m = Move((x, y), player=self.cn.next_player)
                        if not has_filter or m.gtp() in good_moves:
                            endgame_moves.append((m, human_policy[idx]))
            if endgame_moves:
                top_move = max(endgame_moves, key=lambda x: x[1])
                self.game.katrain.log(
                    f"[HuntStrategy] Endgame: playing top humanPolicy move {top_move[0].gtp()}",
                    OUTPUT_DEBUG,
                )
                return top_move[0], f"Endgame: played top humanPolicy move {top_move[0].gtp()}."

        # --- ターゲット記憶保存 ---
        if hunt_pursue_enabled:
            self.cn.hunt_previous_targets = [
                {
                    "coords": list(group),
                    "size": len(group),
                }
                for _, _, group in targets
            ]

        # デバッグ: 上位5手表示
        top5 = sorted(moves, key=lambda x: -x[1])[:5]
        top_str = "\n".join([f"#{i+1}: {m.gtp()} weight={w:.4f}" for i, (m, w) in enumerate(top5)])
        self.game.katrain.log(f"[{self.__class__.__name__}] Top 5:\n{top_str}", OUTPUT_DEBUG)

        # タイブレーク
        tiebreak_result = self._try_tiebreak(top5, move_infos, player_sign, filtered_count, top_str)
        if tiebreak_result:
            return tiebreak_result

        # 最終選択（子クラスでオーバーライド可能）
        return self._select_final_move(moves, phase_name, move_infos, best_score,
                                       best_gtp_by_score, player_sign, hunt_max_loss,
                                       filtered_count, top_str, human_policy)


@register_strategy(AI_HUNT_DIVERGE)
class HuntDivergenceStrategy(HuntStrategy):
    """狩猟戦略（一致率低減版） — HuntStrategyの棋風を維持しつつAI最善手一致率を低減する"""

    def _select_final_move(self, moves, phase_name, move_infos, best_score,
                           best_gtp_by_score, player_sign, hunt_max_loss,
                           filtered_count, top_str, human_policy):
        """温度なしのweighted selection + Best-move dodge。"""
        # 通常のweighted selection（温度なし）
        selected = weighted_selection_without_replacement(moves, 1)[0]
        move = selected[0]

        # Best-move dodge: 選ばれた手がKataGo最善手なら、僅差+humanPolicy上位の代替手に差し替え
        if move_infos and best_gtp_by_score and move.gtp() == best_gtp_by_score:
            dodge_max_loss = self.settings.get("hunt_dodge_max_loss", 1.0)
            dodge_top_n = int(self.settings.get("hunt_dodge_top_n", 3))

            # 候補手プール内でのcombined weight順位を算出（proximity/intensity込みで棋風を維持）
            weight_by_gtp = {m.gtp(): w for m, w in moves if m.coords}
            sorted_by_weight = sorted(weight_by_gtp.items(), key=lambda x: -x[1])
            top_n_gtps = {gtp for gtp, _ in sorted_by_weight[:dodge_top_n]}

            # スコアマップ
            score_map = {mi.get("move", ""): mi.get("scoreLead", 0) for mi in move_infos}

            # 代替候補: スコア僅差 + humanPolicy上位N + 非最善手
            alternatives = []
            for m, w in moves:
                gtp = m.gtp()
                if gtp == best_gtp_by_score or gtp not in top_n_gtps or gtp not in score_map:
                    continue
                loss = player_sign * (best_score - score_map[gtp])
                if loss <= dodge_max_loss:
                    w_rank = next(i for i, (g, _) in enumerate(sorted_by_weight) if g == gtp) + 1
                    alternatives.append((m, loss, w_rank))

            if alternatives:
                best_alt = min(alternatives, key=lambda x: x[1])
                alt_move, alt_loss, alt_rank = best_alt
                self.game.katrain.log(
                    f"[HuntDivergenceStrategy] Best-move dodge: {best_gtp_by_score} -> {alt_move.gtp()} "
                    f"(loss={alt_loss:.2f}, weight rank={alt_rank}/{len(sorted_by_weight)})",
                    OUTPUT_DEBUG,
                )
                move = alt_move
            else:
                self.game.katrain.log(
                    f"[HuntDivergenceStrategy] Best-move dodge: no alternative "
                    f"(best={best_gtp_by_score}, candidates checked={len(moves)-1})",
                    OUTPUT_DEBUG,
                )

        self.game.katrain.log(f"[HuntDivergenceStrategy] Selected: {move.gtp()} ({phase_name})", OUTPUT_DEBUG)

        ai_thoughts = (
            f"\n{top_str}\n\n{phase_name}: played {move.gtp()} "
            f"({filtered_count} bad moves filtered)"
        )
        return move, ai_thoughts


def generate_ai_move(game: Game, ai_mode: str, ai_settings: Dict) -> Tuple[Optional[Move], Optional[GameNode]]:
    """Generate a move using the selected AI strategy

    上流 v1.20.0 の修正: (1) 設定に無い戦略名は既定戦略へフォールバック（KeyError で落ちない）、
    (2) 新規対局／エンジン再起動で解析が捨てられたら待ち続けずに (None, None) を返す、
    (3) 着手は戦略が見ていた局面にだけ打つ＝生成中に局面が動いていたら捨てて (move, None) を返す。
    """
    strategy_class = STRATEGY_REGISTRY.get(ai_mode)
    if strategy_class is None:
        game.katrain.log(f"AI strategy '{ai_mode}' not found, falling back to '{AI_DEFAULT}'", OUTPUT_ERROR)
        strategy_class = STRATEGY_REGISTRY[AI_DEFAULT]
    strategy = strategy_class(game, ai_settings)

    game.katrain.log(f"Generating move using {strategy.__class__.__name__} (mode {ai_mode})", OUTPUT_DEBUG)
    try:
        move, ai_thoughts = strategy.generate_move()
    except AnalysisDiscardedException as e:
        game.katrain.log(f"Discarding AI move: {e}", OUTPUT_DEBUG)
        return None, None

    played_node = game.play(move, expected_node=strategy.cn)
    if played_node is None:
        game.katrain.log(f"Discarding AI move {move.gtp()}: position changed", OUTPUT_DEBUG)
        return move, None
    played_node.ai_thoughts = ai_thoughts
    # 戦略が残した決定の記録（難解の罠かどうか等）。盤面監視の輪の「罠」表示が読む（board-watch spec 追記15）
    played_node.ai_decision = getattr(strategy, "ring_decision", None) or getattr(strategy, "last_decision_info", None)
    game.katrain.log(f"Move generation complete: {move.gtp()} -- {ai_thoughts}", OUTPUT_DEBUG)
    return move, played_node
