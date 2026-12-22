"""小窓の置き場所の計算（spec 2026-12-22-compact-window-design.md）"""

import pytest

from katrain.core.compact_window import (
    PAGE_BOARD,
    PAGE_REPORT,
    client_rect,
    contains,
    other_page,
    outer_size,
    overlap_area,
    parse_saved_rect,
    pick_rect,
    resize_beside,
    switch_rect,
)

AREA = (0, 0, 1920, 1032)
SIZE, MIN = (270, 500), (210, 390)
PORTRAIT_LEFT = (40, 0, 640, 1030)  # BlueStacks の縦画面（左寄せ）
PORTRAIT_RIGHT = (1300, 0, 1900, 1030)
LANDSCAPE = (60, 2, 1846, 1030)  # 横画面でほぼ全画面（左右の空きは 60 と 74）
LANDSCAPE_BOARD = (500, 60, 1440, 1000)


def test_pages_toggle():
    assert other_page(PAGE_REPORT) == PAGE_BOARD
    assert other_page(PAGE_BOARD) == PAGE_REPORT
    assert other_page("") == PAGE_BOARD


def test_placed_right_of_app():
    assert pick_rect(AREA, SIZE, MIN, app=PORTRAIT_LEFT) == (640, 0, 910, 500)


def test_placed_left_when_right_has_no_room():
    rect = pick_rect(AREA, SIZE, MIN, app=PORTRAIT_RIGHT)
    assert rect == (1030, 0, 1300, 500)
    assert overlap_area(rect, PORTRAIT_RIGHT) == 0


def test_shrinks_to_the_gap():
    app = (0, 0, 1690, 1030)  # 右の空き 230 < 270、最小の幅 210 は入る
    assert pick_rect(AREA, SIZE, MIN, app=app) == (1690, 0, 1920, 500)


def test_prefers_full_width_on_left_over_shrinking_on_right():
    app = (300, 0, 1690, 1030)  # 右 230（縮めれば入る）・左 300（そのまま入る）
    rect = pick_rect(AREA, SIZE, MIN, app=app)
    assert rect == (30, 0, 300, 500)


def test_no_side_room_avoids_the_board():
    rect = pick_rect(AREA, SIZE, MIN, app=LANDSCAPE, board=LANDSCAPE_BOARD)
    assert overlap_area(rect, LANDSCAPE_BOARD) == 0
    assert contains(AREA, rect)
    assert rect[2] - rect[0] == SIZE[0]  # 元の大きさで避けられるなら縮めない


def test_no_side_room_and_huge_board_uses_least_overlap():
    board = (100, 40, 1800, 1000)
    rect = pick_rect(AREA, SIZE, MIN, app=LANDSCAPE, board=board)
    worst = pick_rect(AREA, SIZE, SIZE, app=LANDSCAPE, board=board)
    assert overlap_area(rect, board) <= overlap_area(worst, board)
    assert contains(AREA, rect)


def test_no_side_room_and_unknown_board():
    rect = pick_rect(AREA, SIZE, MIN, app=LANDSCAPE)
    assert rect[2] == LANDSCAPE[2] and rect[1] == LANDSCAPE[1]


def test_without_app_goes_to_the_right_edge():
    assert pick_rect(AREA, SIZE, MIN) == (1650, 0, 1920, 500)


def test_saved_position_is_kept_only_while_it_is_usable():
    saved = (1400, 300, 1670, 800)
    assert pick_rect(AREA, SIZE, MIN, app=PORTRAIT_LEFT, saved=saved) == saved
    # アプリの窓に掛かる・画面の外なら置き直す
    assert pick_rect(AREA, SIZE, MIN, app=PORTRAIT_RIGHT, saved=saved) != saved
    assert pick_rect(AREA, SIZE, MIN, app=PORTRAIT_LEFT, saved=(3000, 0, 3270, 500)) != (3000, 0, 3270, 500)


def test_saved_position_over_a_full_width_app_is_kept_unless_it_covers_the_board():
    beside_board, on_board = (1500, 400, 1770, 900), (900, 400, 1170, 900)
    assert pick_rect(AREA, SIZE, MIN, app=LANDSCAPE, board=LANDSCAPE_BOARD, saved=beside_board) == beside_board
    assert overlap_area(pick_rect(AREA, SIZE, MIN, LANDSCAPE, LANDSCAPE_BOARD, on_board), LANDSCAPE_BOARD) == 0


def test_app_partly_off_screen_and_second_monitor():
    area = (1920, 0, 3840, 1032)
    app = (1900, -8, 2500, 1040)
    rect = pick_rect(area, SIZE, MIN, app=app)
    assert rect == (2500, 0, 2770, 500)


def test_too_tall_for_the_screen_is_clipped():
    assert pick_rect((0, 0, 1000, 400), SIZE, MIN, app=(0, 0, 500, 400)) == (500, 0, 770, 400)


@pytest.mark.parametrize("app", [PORTRAIT_LEFT, PORTRAIT_RIGHT])
def test_switching_pages_keeps_the_edge_next_to_the_app(app):
    board_size, board_min = (400, 490), (260, 350)
    report = pick_rect(AREA, SIZE, MIN, app=app)
    board = switch_rect(report, board_size, board_min, AREA, app=app)
    assert overlap_area(board, app) == 0
    assert (board[2] - board[0], board[3] - board[1]) == board_size
    assert switch_rect(board, SIZE, MIN, AREA, app=app) == report  # 往復で場所がずれていかない


def test_switching_replaces_when_it_would_cover_the_app():
    rect = (1000, 0, 1270, 500)  # アプリ（1300〜）の左だが、アプリの中心より左にいる＝右端基準で広がる
    assert overlap_area(switch_rect(rect, (400, 490), (260, 350), AREA, app=PORTRAIT_RIGHT), PORTRAIT_RIGHT) == 0
    # アプリと画面の右端の間に入っている小窓は、広げる余地が無ければ左へ回る
    app = (600, 0, 1640, 1030)
    rect = pick_rect(AREA, SIZE, MIN, app=app)
    assert rect[0] == 1640
    assert overlap_area(switch_rect(rect, (400, 490), (260, 350), AREA, app=app), app) == 0


def test_resize_without_app_keeps_top_left():
    assert resize_beside((100, 50, 370, 550), (400, 490), AREA) == (100, 50, 500, 540)


def test_client_rect_round_trip():
    margins = (1, 31, 1, 1)
    outer = (640, 0, *outer_size((270, 470), margins))
    outer = (640, 0, 640 + outer[2], outer[3])
    assert client_rect(outer, margins) == (641, 31, 270, 470)


@pytest.mark.parametrize("bad", [None, [], "abc", [1, 2, 3], [0, 0, 10, 10], [0, 0, "x", 500], 5])
def test_saved_rect_is_validated(bad):
    assert parse_saved_rect(bad) is None


def test_saved_rect_ok():
    assert parse_saved_rect([1.0, 2, 300, 500]) == (1, 2, 300, 500)
