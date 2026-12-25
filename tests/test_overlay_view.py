"""重ね描きと KaTrain のつなぎ（overlay_view.py）。窓は作らず、局面の照合と座標の変換を検査する"""

import types

import pytest

from katrain.core import board_overlay as ov
from katrain.core.base_katrain import KaTrainBase
from katrain.core.board_watch import AppBoardReader, stones_to_grid
from katrain.core.game import Game, Move
from katrain.gui.overlay_view import BoardOverlayMixin

SIZE = 9


class Engine:
    def request_analysis(self, *args, **kwargs):
        pass

    def on_new_game(self):
        pass


class Host(BoardOverlayMixin, KaTrainBase):
    board_overlay = ()  # Kivy の部品ではないので普通の属性にする

    def __init__(self):
        super().__init__(force_package_config=True, debug_level=0)
        self._config["board_watch"] = {**self._config["board_watch"], "overlay": "on", "overlay_layers": list(ov.OVERLAY_LAYERS)}
        self.saved, self.status = [], []
        self.controls = types.SimpleNamespace(set_status=lambda text, *_: self.status.append(text))
        self.game = Game(self, Engine(), game_properties={"SZ": SIZE})
        self.state = None

    def save_config(self, key=None):
        cfg = self._config["board_watch"]
        self.saved.append((key, cfg["overlay"], cfg["overlay_layers"]))

    def _board_watch_state(self):
        return self.state

    def _spectate_state(self, session, stash):
        stash["tip"] = session["tip"]
        return self.state

    def play(self, gtp):
        self.game.play(Move.from_gtp(gtp, player=self.game.current_node.next_player))
        return self.game.current_node

    def grid(self):
        return stones_to_grid(((s.coords, s.player) for s in self.game.stones), SIZE)


class Feed:
    def __init__(self):
        self.synced, self.dirty = [], 0

    def sync(self, positions):
        self.synced.append(tuple(positions))

    def mark_dirty(self):
        self.dirty += 1


@pytest.fixture
def host():
    return Host()


def analysed(node, ownership=(), moves=()):
    """ownership: {GTP: 値}、moves: [(GTP, 損失, visits), ...]（最善から順）を KataGo の形で書く"""
    values = [0.0] * SIZE * SIZE
    for gtp, value in dict(ownership).items():
        x, y = Move.from_gtp(gtp).coords
        values[(SIZE - 1 - y) * SIZE + x] = value  # KataGo の並びは上の行から
    sign = node.player_sign(node.next_player)
    node.analysis = {
        "root": {"scoreLead": 0.0, "winrate": 0.5, "visits": 500},
        "moves": {
            gtp: {"move": gtp, "order": order, "scoreLead": -sign * loss, "winrate": 0.5, "visits": visits, "pv": [gtp]}
            for order, (gtp, loss, visits) in enumerate(moves)
        },
        "ownership": values if ownership else None,
        "policy": None,
        "completed": True,
    }


def test_marks_use_the_katrain_coordinates_and_the_mover_side(host):
    """C8 は上から2行目・左から3列目。対角線を挟んで反対の点 (2,1) と取り違えると落ちる"""
    host.play("E5")  # 次は白番＝損失の符号が逆になる
    node = host.game.current_node
    analysed(node, {"C8": -0.9, "E5": 0.9}, [("G3", 0.0, 400), ("H7", 2.0, 60), ("A2", 3.0, 3)])
    marks = host._overlay_marks(node, host.grid())
    assert marks[0] == ov.AreaMark(1, 2, "W", 0.9, False)
    assert [(m.row, m.col, m.text, m.best) for m in marks[1:]] == [(6, 6, "0", True), (2, 7, "-2.0", False)]
    assert marks[1].color == (30, 150, 0) and marks[2].color != marks[1].color


def test_territory_mode_has_no_candidates(host):
    host._config["board_watch"]["overlay_layers"] = ["territory"]
    analysed(host.game.root, {"C8": 0.9}, [("G3", 0.0, 400)])
    assert host._overlay_marks(host.game.root, host.grid()) == [ov.AreaMark(1, 2, "B", 0.9, False)]


def test_until_analysed_the_parent_ownership_is_used_without_marking_the_new_stone_dead(host):
    host.play("E5")
    analysed(host.game.root, {"C8": 0.9, "E5": -0.8}, [("G3", 0.0, 400)])
    marks = host._overlay_marks(host.game.current_node, host.grid())
    assert marks == [ov.AreaMark(1, 2, "B", 0.9, False)]  # 1手前の候補手は描かない


def test_the_ai_move_not_yet_played_in_the_app_is_always_drawn(host):
    before = host.grid()
    moves = [(f"{c}5", i * 0.5, 100) for i, c in enumerate("ABCDEFGHJ")]
    analysed(host.game.root, {}, moves)
    assert len(host._overlay_marks(host.game.root, before)) == ov.MAX_CANDIDATES
    host.play("J5")  # 9番目の候補
    assert (4, 8) in {(m.row, m.col) for m in host._overlay_marks(host.game.root, before)}


def test_game_state_hands_the_watched_boards_to_the_feed(host):
    feed = host._overlay_feed = Feed()
    before = host.grid()
    node = host.play("E5")
    host.state = types.SimpleNamespace(current_grid=host.grid(), previous_grid=before)
    assert host.overlay_game_state() is host.state
    assert feed.synced == [((node, host.grid()), (node.parent, before))]
    host.state = None
    assert host.overlay_game_state() is None and feed.synced[-1] == ()


def test_a_move_during_the_snapshot_skips_the_round(host):
    feed = host._overlay_feed = Feed()
    state = types.SimpleNamespace(current_grid=host.grid(), previous_grid=None)

    def racing():
        host.play("E5")
        return state

    host._board_watch_state = racing
    assert host.overlay_game_state() is state and feed.synced == []


def test_spectating_offers_every_position_newest_first(host):
    feed = host._overlay_feed = Feed()
    grids = [host.grid()]
    for gtp in ("E5", "C8"):
        host.play(gtp)
        grids.append(host.grid())
    tip = host.game.current_node
    host.state = types.SimpleNamespace(tip_grid=grids[-1], ancestor_grids=tuple(grids[:-1]))
    host.overlay_spectate_state({"tip": tip}, {})
    assert feed.synced == [((tip, grids[2]), (tip.parent, grids[1]), (tip.parent.parent, grids[0]))]


def test_hotkey_and_buttons_save_what_is_shown(host, monkeypatch):
    monkeypatch.setattr(ov.BoardOverlay, "available", staticmethod(lambda: True))
    feed = host._overlay_feed = Feed()
    host.overlay_load_mode()
    assert host.board_overlay == ["territory", "dead", "moves"]

    def check(shown, on, layers):
        assert host.board_overlay == shown and host.saved[-1] == ("board_watch", on, layers)

    host.overlay_toggle_layer("territory")
    check(["dead", "moves"], "on", ["dead", "moves"])
    host.overlay_toggle()
    check([], "off", ["dead", "moves"])
    host.overlay_toggle()  # 選んだ組み合わせが戻る
    check(["dead", "moves"], "on", ["dead", "moves"])
    host.overlay_toggle_layer("dead")
    host.overlay_toggle_layer("moves")  # 最後の1つを消す
    check([], "off", ["moves"])
    host.overlay_toggle()
    check(["moves"], "on", ["moves"])
    host.overlay_toggle()
    host.overlay_toggle_layer("territory")  # 非表示から押すと、押した種類だけが出る
    check(["territory"], "on", ["territory"])
    assert feed.dirty == len(host.saved) == len(host.status) == 8


def test_only_a_change_of_the_rings_redraws(host):
    feed = host._overlay_feed = Feed()
    host.overlay_set_rings([(1, 2)])
    host.overlay_set_rings([(1, 2)])
    host.overlay_set_rings([], [(1, 2)])
    host.overlay_set_rings([])
    assert feed.dirty == 3


def test_a_ring_without_a_letter_always_shows_the_loss(host):
    analysed(host.game.root, (), [("G3", 0.0, 400), ("A2", 6.0, 3)])
    host.overlay_set_rings([], [(7, 0)])
    marks = host._overlay_marks(host.game.root, host.grid())
    assert [(m.row, m.col, m.text) for m in marks] == [(6, 6, "0"), (7, 0, "-6.0")]
    assert [m.ringed for m in marks] == [False, True]
    host.overlay_set_rings([(7, 0)], [(7, 0)])  # 字のある輪は、条件から外れた手を描かない
    assert len(host._overlay_marks(host.game.root, host.grid())) == 1


def test_without_the_window_support_the_watcher_reads_the_board_directly(host, monkeypatch):
    monkeypatch.setattr(ov.BoardOverlay, "available", staticmethod(lambda: False))
    reader = AppBoardReader("x", [9])
    assert host.overlay_open(reader) == reader.read and host._overlay_feed is None
