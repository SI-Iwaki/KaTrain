"""対局アプリの盤への重ね描き（spec 2026-12-22-board-overlay-design.md）を KaTrain につなぐ。

`KaTrainGui` に混ぜて使う。描く局面の照合と描画は `katrain.core.board_overlay` が行い、ここは設定の切り替えと、
局面・解析の受け渡しだけをする。局面を渡す側（`overlay_*_state`）は監視スレッドで動く。
"""

from kivy.properties import OptionProperty

from katrain.core import board_overlay as ov
from katrain.core.constants import OUTPUT_INFO, STATUS_INFO
from katrain.core.lang import i18n
from katrain.core.sgf_parser import Move
from katrain.core.utils import evaluation_class
from katrain.gui.theme import Theme


class BoardOverlayMixin:
    board_overlay = OptionProperty(ov.OVERLAY_OFF, options=list(ov.OVERLAY_MODES))  # 小窓のボタンの表示

    _overlay_feed = None
    _overlay_lettered = frozenset()  # 字のある輪が出ている交点 (行, 列)

    # --- 切り替え（Kivy スレッド） ---
    def overlay_load_mode(self):
        self.board_overlay = ov.overlay_mode(self._config.get("board_watch"))

    def overlay_cycle(self):
        """なし → 全部 → 地だけ → なし。監視していなくても切り替わり、次の監視から効く"""
        if not ov.BoardOverlay.available():
            self.log("board_overlay: 重ね描きは Windows 専用です", OUTPUT_INFO)
            return
        mode = ov.next_overlay_mode(self.board_overlay)
        self._config.setdefault("board_watch", {})["overlay"] = mode
        self.save_config("board_watch")
        self.board_overlay = mode
        self.overlay_mark_dirty()
        self.controls.set_status(i18n._("overlay:status:" + mode), STATUS_INFO)

    # --- 監視の開始と終了 ---
    def overlay_open(self, reader):
        """監視・観戦の開始時に呼ぶ。戻り値を監視の capture_fn に渡す（読む盤は reader.read と同じ）"""
        self.overlay_close()
        if not ov.BoardOverlay.available():
            return reader.read
        self._overlay_feed = ov.OverlayFeed(
            reader,
            ov.BoardOverlay(log=lambda message: self.log(message, OUTPUT_INFO)),
            self._overlay_marks,
            lambda: ov.overlay_mode(self._config.get("board_watch")),
            log=lambda message: self.log(message, OUTPUT_INFO),
        )
        return self._overlay_feed.capture

    def overlay_close(self):
        feed, self._overlay_feed = self._overlay_feed, None
        self._overlay_lettered = frozenset()
        if feed is not None:
            feed.close()

    def overlay_mark_dirty(self):
        feed = self._overlay_feed
        if feed is not None:
            feed.mark_dirty()

    def overlay_set_lettered(self, points):
        points = frozenset(points)
        if points != self._overlay_lettered:
            self._overlay_lettered = points
            self.overlay_mark_dirty()

    # --- 局面の受け渡し（監視スレッド） ---
    def overlay_game_state(self):
        """対局監視の get_state_fn。監視が判定に使う盤をそのまま重ね描きの照合にも使う"""
        node = self.game.current_node if self.game else None
        state = self._board_watch_state()
        feed = self._overlay_feed
        if feed is not None:
            if state is None:
                feed.sync(())
            elif self.game and self.game.current_node is node:  # 途中で局面が進んだ周は見送る（ノードと盤が食い違う）
                feed.sync(((node, state.current_grid), (node.parent, state.previous_grid)))
        return state

    def overlay_spectate_state(self, session, stash):
        """観戦の get_state_fn。アプリが過去の局面を表示しているときは、その局面を描く"""
        state = self._spectate_state(session, stash)
        feed = self._overlay_feed
        if feed is not None:
            if state is None:
                feed.sync(())
            else:
                nodes = stash["tip"].nodes_from_root
                grids = (*state.ancestor_grids, state.tip_grid)
                feed.sync(tuple(zip(nodes, grids))[::-1] if len(nodes) == len(grids) else ((nodes[-1], grids[-1]),))
        return state

    # --- 印の材料 ---
    def _overlay_marks(self, node, grid):
        size = len(grid)

        def cell(coords):  # KaTrain の座標（下が 0）→ (行, 列)
            return size - 1 - coords[1], coords[0]

        # 解析が届くまでは1手前の見込みを使う（KaTrain の盤と同じ。印が毎手消えて点滅するのを防ぐ）
        ownership, fresh = node.ownership, set()
        if not ownership and node.parent:
            ownership = node.parent.ownership
            fresh = {cell(m.coords) for m in node.move_with_placements if m.coords}  # 打つ前の見込みでは死に石に見える
        candidates = []
        if ov.overlay_mode(self._config.get("board_watch")) == ov.OVERLAY_ALL and node.analysis.get("moves"):
            for d in node.candidate_moves:
                coords = Move.from_gtp(d["move"]).coords
                if coords is not None:
                    candidates.append(ov.Candidate(*cell(coords), d["pointsLost"], d["visits"], d["order"] == 0))
        current = self.game.current_node if self.game else None  # アプリでまだ打っていない AI の手は必ず描く
        ahead = current is not None and current.parent is node and current.move and current.move.coords
        trainer = self._config.get("trainer") or {}
        colors = Theme.EVAL_COLORS[trainer.get("theme", "theme:normal")]
        thresholds = trainer["eval_thresholds"]

        def color(loss):
            return tuple(round(c * 255) for c in colors[evaluation_class(loss, thresholds)][:3])

        return ov.overlay_marks(
            grid,
            ownership,
            candidates,
            color,
            trainer.get("low_visits", 25),
            self._overlay_lettered,
            fresh,
            {cell(ahead)} if ahead else (),
        )
