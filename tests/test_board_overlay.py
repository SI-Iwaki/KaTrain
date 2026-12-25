"""重ね描き（spec 2026-12-22-board-overlay-design.md）。窓は作らず、印の決定・配置・描画・照合を検査する"""

import pytest
from PIL import Image

from katrain.core.board_overlay import (
    LAYER_AREA,
    LAYER_DEAD,
    LAYER_MOVES,
    AREA_COLORS,
    DEAD_ALPHA,
    MAX_CANDIDATES,
    OVERLAY_LAYERS,
    REDRAW_MIN_SEC,
    AreaMark,
    Candidate,
    MoveMark,
    OverlayFeed,
    loss_text,
    overlay_marks,
    overlay_state,
    place_marks,
    render_bgra,
    toggle_layer,
    visible_layers,
)
from katrain.core.board_watch import AppBoardReader

SIZE = 9
RED, GREEN = (200, 0, 0), (0, 150, 0)


def board(*stones):
    grid = [["."] * SIZE for _ in range(SIZE)]
    for row, col, side in stones:
        grid[row][col] = side
    return grid


def owned(*values):
    out = [0.0] * SIZE * SIZE
    for row, col, value in values:
        out[row * SIZE + col] = value
    return out


def color(loss):
    return GREEN if loss < 1 else RED


def points(cell=40, left=100, top=200):
    return [[(left + cell * col, top + cell * row) for col in range(SIZE)] for row in range(SIZE)]


def test_territory_and_dead_stones():
    grid = board((2, 6, "B"), (3, 6, "W"), (4, 6, "B"))
    ownership = owned((1, 7, -0.9), (2, 6, 0.9), (3, 6, 0.8), (4, 6, -0.4), (0, 0, 0.4))
    assert overlay_marks(grid, ownership, [], color) == [
        AreaMark(1, 7, "W", 0.9, False),
        AreaMark(3, 6, "B", 0.8, True),  # 黒に取られそうな白石
        AreaMark(4, 6, "W", 0.4, True),
    ]  # 生きている黒石 (2,6) と弱い見込み (0,0) は描かない


def test_candidates_hide_the_territory_below_and_skip_stones():
    grid = board((5, 1, "B"))
    candidates = [
        Candidate(0, 7, -0.3, 5, True),  # 探索が少なくても最善手は出す
        Candidate(5, 1, 0.5, 900, False),  # 盤には石がある
        Candidate(6, 2, 2.34, 100, False),
        Candidate(7, 2, 1.0, 10, False),  # 探索が足りない
        Candidate(8, 2, 2.6, 100, False),  # 損が大きい
    ]
    marks = overlay_marks(grid, owned((0, 7, 1.0), (6, 2, 1.0)), candidates, color, min_visits=25)
    assert marks == [MoveMark(0, 7, "0", GREEN, True), MoveMark(6, 2, "-2.3", RED, False)]


def test_only_a_few_moves_are_drawn_but_the_ai_move_always_is():
    candidates = [Candidate(0, col, 0.1 * col, 100, col == 0) for col in range(8)] + [Candidate(5, 1, 7.0, 3, False)]
    marks = overlay_marks(board(), None, candidates, color, min_visits=25, keep={(5, 1)})
    assert [(m.row, m.col) for m in marks] == [(0, col) for col in range(MAX_CANDIDATES)] + [(5, 1)]


def test_each_layer_is_drawn_separately():
    grid = board((3, 6, "W"))
    args = grid, owned((3, 6, 0.8), (1, 7, -0.9), (0, 2, 0.9)), [Candidate(0, 2, 0.0, 99, True)], color
    area, dead = AreaMark(1, 7, "W", 0.9, False), AreaMark(3, 6, "B", 0.8, True)
    move = MoveMark(0, 2, "0", GREEN, True)
    assert overlay_marks(*args, layers=(LAYER_AREA,)) == [AreaMark(0, 2, "B", 0.9, False), area]
    assert overlay_marks(*args, layers=(LAYER_DEAD,)) == [dead]
    assert overlay_marks(*args, layers=(LAYER_MOVES,)) == [move]
    assert overlay_marks(*args, layers=OVERLAY_LAYERS) == [area, dead, move]


def test_points_with_a_lettered_ring_keep_the_color_but_not_the_number():
    marks = overlay_marks(
        board(), owned((3, 1, 1.0)), [Candidate(0, 7, 2.0, 99, False)], color, plain_points={(0, 7), (3, 1)}
    )
    assert marks == [MoveMark(0, 7, "", RED, False)]


@pytest.mark.parametrize("loss, text", [(-1.0, "0"), (0.04, "0"), (0.05, "-0.1"), (9.94, "-9.9"), (12.4, "-12")])
def test_loss_text(loss, text):
    assert loss_text(loss) == text


def pixel(picture, x, y):
    img = Image.frombytes("RGBA", (picture.width, picture.height), render_bgra(picture))
    b, g, r, a = img.getpixel((x - picture.left, y - picture.top))
    return (r, g, b, a)


def test_marks_are_drawn_on_their_own_intersection():
    """行と列を取り違えると落ちるように、対角線から外れた点だけを使う"""
    grid = points()
    marks = [AreaMark(1, 7, "B", 1.0, False), MoveMark(6, 2, "", RED, False)]
    picture = place_marks(marks, grid, 40)
    assert pixel(picture, *grid[1][7]) == AREA_COLORS["B"]
    x, y = grid[6][2]
    red = pixel(picture, x - 16, y)  # 最善手でない丸は、輪だけが評価の色
    assert red[0] > 150 and red[1:3] == (0, 0)
    assert pixel(picture, *grid[7][1])[3] == 0 and pixel(picture, *grid[2][6])[3] == 0
    assert picture.left <= 100 - 20 and picture.top <= 200 - 20  # 端の交点の印が切れない


def test_moves_share_the_exact_center_with_the_ring():
    from katrain.core.screen_marker import ring_geometry

    for cell in (18.3, 30.7, 38.0, 41.26, 55.5, 61.5):
        for shift in (0.0, 0.3, 0.5, 0.8):
            grid = [[(100 + shift + col * cell, 50 + shift + row * cell) for col in range(SIZE)] for row in range(SIZE)]
            picture = place_marks([MoveMark(6, 2, "0", RED, False)], grid, cell)
            (x, y, sprite), (left, top, size, _t) = picture.items[0], ring_geometry(*grid[6][2], cell)
            assert 2 * (picture.left + x) + sprite.size == 2 * left + size
            assert 2 * (picture.top + y) + sprite.size == 2 * top + size
            assert sprite.size < size


def test_a_move_under_a_ring_has_no_edge_of_its_own():
    grid = points()
    marks = overlay_marks(board(), None, [Candidate(6, 2, 2.0, 99, False)], color, rings={(6, 2)})
    assert marks == [MoveMark(6, 2, "-2.0", RED, False, True)]
    r, g, b, a = pixel(place_marks(marks, grid, 40), grid[6][2][0] - 14, grid[6][2][1])
    assert r == g == b == a > 0


def test_every_sprite_stays_inside_the_window_and_its_cell():
    marks = [
        MoveMark(row, col, "-9.9", RED, True) if (row + col) % 2 else AreaMark(row, col, "W", 1.0, True)
        for row in range(SIZE)
        for col in range(SIZE)
    ]
    for cell in (18.3, 30.7, 61.5):
        grid = [[(col * cell, row * cell) for col in range(SIZE)] for row in range(SIZE)]
        picture = place_marks(marks, grid, cell)
        for x, y, sprite in picture.items:
            assert 0 <= x and x + sprite.size <= picture.width and 0 <= y and y + sprite.size <= picture.height
            assert sprite.size <= cell
        assert len(render_bgra(picture)) == picture.width * picture.height * 4


def test_territory_tiles_leave_no_gap_and_no_overlap():
    marks = [AreaMark(row, col, "W", 1.0, False) for row in range(SIZE) for col in range(SIZE)]
    for cell in (18.3, 30.7, 61.5):
        grid = [[(7.4 + col * cell, 3.8 + row * cell) for col in range(SIZE)] for row in range(SIZE)]
        picture = place_marks(marks, grid, cell)
        width = max(x + t.width for x, _y, t in picture.items) - min(x for x, _y, _t in picture.items)
        height = max(y + t.height for _x, y, t in picture.items) - min(y for _x, y, _t in picture.items)
        assert sum(t.width * t.height for _x, _y, t in picture.items) == width * height
        alpha = Image.frombytes("RGBA", (picture.width, picture.height), render_bgra(picture)).getchannel("A")
        assert alpha.histogram()[AREA_COLORS["W"][3]] == width * height


def test_dead_stone_cross_is_red_in_the_middle_only():
    grid = points()
    picture = place_marks([AreaMark(1, 7, "B", 1.0, True)], grid, 40)
    x, y = grid[1][7]
    red = pixel(picture, x, y)
    assert red[3] == DEAD_ALPHA and red[0] > 0.8 * DEAD_ALPHA and red[1] < 0.3 * DEAD_ALPHA  # 事前乗算
    assert pixel(picture, x - 9, y)[3] == 0  # ×の腕の間は石が見える


@pytest.mark.parametrize(
    "cfg, on, layers",
    [
        (None, False, ("dead", "moves")),
        ({"overlay": "broken", "overlay_layers": "moves"}, False, ("dead", "moves")),
        ({"overlay": "on", "overlay_layers": []}, True, ("dead", "moves")),
        ({"overlay": "on", "overlay_layers": ["moves", "territory", "x"]}, True, ("territory", "moves")),
        ({"overlay": "off", "overlay_layers": ["territory"]}, False, ("territory",)),
        ({"overlay": "all"}, True, OVERLAY_LAYERS),  # 前の版の値
        ({"overlay": "territory"}, True, ("territory", "dead")),
    ],
)
def test_overlay_state(cfg, on, layers):
    assert overlay_state(cfg) == (on, layers)
    assert visible_layers(cfg) == (layers if on else ())


def test_toggle_layer():
    assert toggle_layer(("dead", "moves"), "territory") == OVERLAY_LAYERS
    assert toggle_layer(("dead", "moves"), "dead") == ("moves",)
    assert toggle_layer((), "dead") == ("dead",)


@pytest.mark.parametrize(
    "name, size", [("board_watch_fox19_3", 19), ("board_watch_wood9", 9), ("board_watch_before", 9)]
)
def test_screen_points_agree_with_the_ring_positions(name, size):
    """輪（screen_point）と同じ交点を指す＝対応するどの盤でも行と列が合っている"""
    from katrain.core.tsumego_capture import detect_board, detect_size_and_classify

    img = Image.open(f"tests/data/{name}.png").convert("RGB")
    reader = AppBoardReader("x", [9, 13, 19])
    assert reader.screen_points() is None
    reader._window_rect, reader._last_img = (30, 50, 30 + img.width, 50 + img.height), img
    rect, _grid = reader._full_detect(img, detect_board, detect_size_and_classify)
    reader._set_board_rect(rect)
    located, cell = reader.screen_points()
    assert len(located) == size
    for row, col in ((0, 0), (1, size - 2), (size - 1, 2)):
        assert (*located[row][col], cell) == pytest.approx(reader.screen_point(row, col))


# --- 監視との接続 ---
class View:
    def __init__(self):
        self.picture, self.shows, self.closed = None, 0, False

    def show_picture(self, picture):
        self.picture, self.shows = picture, self.shows + 1

    def hide(self):
        self.picture = None

    def close(self):
        self.closed = True


class Feed:
    """1周ずつ進める試験台。frame には読めた盤か例外を渡す"""

    def __init__(self):
        self.now, self.on, self.frame, self.logs, self.asked = 100.0, True, None, [], []
        self.points, self.marks = points(), lambda node, grid: [AreaMark(1, 7, "B", 1.0, False)]
        self.view = View()
        self.feed = OverlayFeed(self, self.view, self._marks, lambda: self.on, lambda: self.now, self.logs.append)

    def read(self):
        if isinstance(self.frame, Exception):
            raise self.frame
        return self.frame

    def screen_points(self):
        return self.points, 40

    def _marks(self, node, grid):
        self.asked.append(node)
        return self.marks(node, grid)

    def step(self, frame, *positions, after=0.4):
        self.now += after
        self.frame = frame
        try:
            self.feed.capture()
        except RuntimeError:
            return
        self.feed.sync(positions)

    @property
    def visible(self):
        return self.view.picture is not None


NOW, BEFORE = board((2, 6, "B"), (3, 6, "W")), board((2, 6, "B"))


def test_draws_the_position_the_app_is_showing():
    t = Feed()
    t.step(BEFORE, ("after", NOW), ("before", BEFORE))  # AI の手をまだアプリで打っていない
    t.step(NOW, ("after", NOW), ("before", BEFORE))
    assert t.asked == ["before", "after"] and t.visible


def test_hides_only_after_the_mismatch_lasts():
    t = Feed()
    t.step(NOW, ("n", NOW))
    t.step(board(), ("n", NOW), after=0.05)
    assert t.visible  # 石が動く間の1周では消さない
    t.step(board(), ("n", NOW), after=1.0)
    assert not t.visible
    t.step(NOW, ("n", NOW))
    assert t.visible


def test_slow_polling_does_not_hide_on_a_single_miss():
    t = Feed()
    t.step(NOW, ("n", NOW))
    t.step(board(), ("n", NOW), after=1.0)  # 観戦は1秒間隔
    assert t.visible


def test_hides_when_the_board_cannot_be_read():
    t = Feed()
    t.step(NOW, ("n", NOW))
    for _ in range(3):
        t.step(RuntimeError("covered"))
    assert not t.visible


def test_redraws_only_for_new_analysis_and_not_too_often():
    t = Feed()
    t.step(NOW, ("n", NOW))
    t.step(NOW, ("n", NOW))
    assert t.view.shows == 1
    t.feed.mark_dirty()
    t.step(NOW, ("n", NOW), after=1.0)
    assert t.view.shows == 2
    t.feed.mark_dirty()
    t.step(NOW, ("n", NOW), after=REDRAW_MIN_SEC / 2)
    assert t.view.shows == 2
    t.step(NOW, ("n", NOW), after=REDRAW_MIN_SEC)
    assert t.view.shows == 3  # 間引いた解析も後で必ず描く


def test_a_new_position_replaces_the_old_marks_at_once():
    t = Feed()
    t.step(BEFORE, ("a", BEFORE))
    t.marks = lambda node, grid: []  # 新しい局面はまだ解析が無い
    t.step(NOW, ("b", NOW), after=0.05)
    assert t.view.picture.items == ()


def test_follows_the_app_window():
    t = Feed()
    t.step(NOW, ("n", NOW))
    left = t.view.picture.left
    t.points = points(left=160)
    t.step(NOW, ("n", NOW), after=0.05)
    assert t.view.picture.left == left + 60


def test_off_hides_and_on_draws_again():
    t = Feed()
    t.step(NOW, ("n", NOW))
    t.on = False
    t.step(NOW, ("n", NOW))
    assert not t.visible
    t.on = True
    t.step(NOW, ("n", NOW))
    assert t.visible


def test_errors_never_reach_the_watcher():
    t = Feed()

    def broken(node, grid):
        raise ValueError("boom")

    t.marks = broken
    for _ in range(5):
        t.step(NOW, ("n", NOW))
    assert len(t.logs) == 1
    t.marks = lambda node, grid: []
    t.step(NOW, ("n", NOW))
    assert t.visible
