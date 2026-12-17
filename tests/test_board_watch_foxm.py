"""盤面監視の野狐囲碁スマホ版（BlueStacks の縦画面）対応のテスト（spec 2026-08-18-board-watch-design.md 追記17）。

tests/data/board_watch_foxm_black.png / _white.png はユーザー提供の対局中の窓全体（19路・親善対局）。
black = 自分（左の mara072）が黒・4手目まで・黒番、white = 自分が白・5手目まで・白番。
盤は従来の格子線検出（木目盤経路）で読めるので、ここで固定するのは「自分の色」の読み取りと、
それが開始時の色の入れ替えと次の対局の張り直し（追記10）にそのまま流れること。Kivy・KataGo 不要。
"""

import os

import pytest
from PIL import Image, ImageDraw

import katrain.core.board_watch as bw
from katrain.core.board_watch import BLACK, EMPTY, WHITE, BoardWatcher, WatchSettings, WatchState

_DATA = os.path.join(os.path.dirname(__file__), "data")
_SELF_BLACK = os.path.join(_DATA, "board_watch_foxm_black.png")
_SELF_WHITE = os.path.join(_DATA, "board_watch_foxm_white.png")
_CASES = [(_SELF_BLACK, (BLACK, WHITE)), (_SELF_WHITE, (WHITE, BLACK))]
# 目視で照合した石の並び (行, 列)（行 0 = 盤の上端）
_STONES = {
    _SELF_BLACK: {(3, 3): WHITE, (3, 15): BLACK, (15, 3): WHITE, (15, 15): BLACK},
    _SELF_WHITE: {(3, 2): BLACK, (3, 15): BLACK, (13, 2): BLACK, (15, 3): WHITE, (15, 16): WHITE},
}
_LAST_MOVER = {_SELF_BLACK: WHITE, _SELF_WHITE: BLACK}  # 直前手の三角印の石

pytestmark = pytest.mark.skipif(
    not all(os.path.exists(p) for p in (_SELF_BLACK, _SELF_WHITE)), reason="野狐スマホ版のスクショが未取得"
)


def _open(path):
    return Image.open(path).convert("RGB")


def _wood_rect(img):
    from katrain.core.tsumego_capture import detect_wood_board

    return detect_wood_board(img)


def _icons(img):
    return bw.fox_mobile_icon_colors(img, _wood_rect(img))


def _stones(grid):
    return {(i, j): v for i, row in enumerate(grid) for j, v in enumerate(row) if v != EMPTY}


def _icon_centers(img):
    """石アイコンの中心の目安（左, 右）と半径。描き換えの合成に使う"""
    x0, y0, x1, _y1 = _wood_rect(img)
    width = x1 - x0
    cy = y0 - bw.FOXM_ICON_DY_RATIO * width
    return (
        (x0 + bw.FOXM_ICON_DX_RATIO * width, cy),
        (x1 - bw.FOXM_ICON_DX_RATIO * width, cy),
        (bw.FOXM_ICON_RADIUS_RATIO * width),
    )


# --- アバターの角の石アイコン（純関数） ---


@pytest.mark.parametrize("path, expected", _CASES)
def test_own_color_is_the_left_avatar_stone(path, expected):
    # 自分は色によらず左（同じ名前が黒でも白でも左に出る）
    assert _icons(_open(path)) == expected
    assert bw.confirmed_near_color(*expected) == expected[0]


@pytest.mark.parametrize("scale", [0.6, 0.75, 1.25, 1.5])
@pytest.mark.parametrize("path, expected", _CASES)
def test_icons_follow_the_window_size(path, expected, scale):
    # BlueStacks は Android の画面を窓に合わせて丸ごと拡縮する＝位置・大きさは盤の幅に対する比で効く
    img = _open(path)
    resized = img.resize((round(img.size[0] * scale), round(img.size[1] * scale)), Image.BILINEAR)
    assert _icons(resized) == expected


@pytest.mark.parametrize(
    "fill", [(0, 0, 0), (30, 30, 30), (128, 128, 128), (200, 200, 200), (225, 225, 225), (255, 255, 255), (200, 40, 40)]
)
@pytest.mark.parametrize("path, expected", _CASES)
def test_avatar_picture_does_not_change_the_reading(path, expected, fill):
    # アバターは利用者が選ぶ画像＝何色でもありうる。アバターの台紙を一色で塗り、その上に石を描き戻す
    original = _open(path)
    img = original.copy()
    draw = ImageDraw.Draw(img)
    (lcx, cy), (rcx, _), radius = _icon_centers(img)
    draw.rectangle((lcx - 4, cy - 6, lcx + 52, cy + 50), fill=fill)
    draw.rectangle((rcx - 52, cy - 6, rcx + 4, cy + 50), fill=fill)
    for cx in (lcx, rcx):
        for y in range(int(cy - radius - 2), int(cy + radius + 3)):
            for x in range(int(cx - radius - 2), int(cx + radius + 3)):
                if (x - cx) ** 2 + (y - cy) ** 2 <= (radius + 0.5) ** 2:
                    img.putpixel((x, y), original.getpixel((x, y)))
    assert _icons(img) == expected


def test_erased_icons_are_unreadable():
    # 石の無い帯（例えば対局前の画面）は色を決めない
    img = _open(_SELF_BLACK)
    draw = ImageDraw.Draw(img)
    for cx, cy in _icon_centers(img)[:2]:
        draw.ellipse((cx - 14, cy - 14, cx + 14, cy + 14), fill=(239, 239, 247))
    assert _icons(img) == (None, None)


def test_same_color_on_both_sides_is_not_confirmed():
    # 右の白石を黒く塗る＝両方黒。どちらが自分の色か言えないので確定しない
    img = _open(_SELF_BLACK)
    _l, (rcx, cy), radius = _icon_centers(img)
    ImageDraw.Draw(img).ellipse((rcx - radius, cy - radius, rcx + radius, cy + radius), fill=(20, 20, 20))
    near, far = _icons(img)
    assert (near, far) == (BLACK, BLACK)
    assert bw.confirmed_near_color(near, far) is None


@pytest.mark.parametrize(
    "name",
    [
        "board_watch_wood9.png",  # 木目盤アプリ（追記7）: 盤の上は黒い帯＝外側の弧も黒い
        "board_watch_wood13.png",
        "board_watch_wood19_before.png",
        "board_watch_wood19_after.png",
        "board_watch_fox_game_white1.png",  # 野狐 PC 版: 帯の位置は窓の外
        "board_watch_fox_spectate1.png",
    ],
)
def test_other_apps_have_no_mobile_icons(name):
    path = os.path.join(_DATA, name)
    if not os.path.exists(path):
        pytest.skip("スクショが未取得")
    assert _icons(_open(path)) == (None, None)


# --- AppBoardReader 経由 ---


def _reader_on(monkeypatch, frames, pale):
    """frames（画像1枚かリスト）を撮影結果として流す。pale=True は黄盤検出を通って「淡い黄の盤」と判定される経路、
    False は黄盤検出が失敗して木目盤へ落ちる経路（同じアプリの盤がフレームによってどちらにもなる＝実測）"""
    from katrain.core import tsumego_capture as tc

    if isinstance(frames, Image.Image):
        frames = [frames]
    queue = list(frames)

    def capture(_rect):
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def detect_board(img):
        if not pale:
            raise ValueError("黄盤ではない")
        return tc.detect_wood_board(img)

    monkeypatch.setattr(
        bw, "_capture_api", lambda: (lambda _t: (0, 0, 600, 1040), capture, detect_board, tc.detect_size_and_classify)
    )
    monkeypatch.setattr(bw, "_board_is_pale", lambda _img, _rect: pale)
    return bw.AppBoardReader("BlueStacks", [9, 13, 19])


@pytest.mark.parametrize("pale", [False, True])
@pytest.mark.parametrize("path, expected", _CASES)
def test_reader_reads_board_and_own_color_on_either_path(monkeypatch, path, expected, pale):
    reader = _reader_on(monkeypatch, _open(path), pale)
    grid = reader.read()
    assert reader.size == 19
    assert reader._pale is pale
    assert _stones(grid) == _STONES[path]
    assert reader.player_icon_colors() == expected
    assert reader.near_player_color() == expected[0]
    assert reader.last_mover_color() == _LAST_MOVER[path]


@pytest.mark.parametrize("path, expected", _CASES)
def test_reader_reads_own_color_with_the_real_dispatch(monkeypatch, path, expected):
    """黄盤検出・淡い黄の判定も本物のまま通す（どちらの経路に入るかは問わない＝検出の改良で変わってよい）"""
    from katrain.core import tsumego_capture as tc

    img = _open(path)
    monkeypatch.setattr(
        bw,
        "_capture_api",
        lambda: (lambda _t: (0, 0) + img.size, lambda _r: img, tc.detect_board, tc.detect_size_and_classify),
    )
    reader = bw.AppBoardReader("BlueStacks", [9, 13, 19])
    assert _stones(reader.read()) == _STONES[path]
    assert reader.profile_name() in ("wood", "fox")
    assert reader.player_icon_colors() == expected
    assert reader.near_player_color() == expected[0]


@pytest.mark.parametrize("path, expected", _CASES)
def test_real_screenshots_import_with_the_ai_to_move(monkeypatch, path, expected):
    """どちらの画面も自分（＝KaTrain の AI）の手番。人間側＝相手の色を渡しても直前手の印から AI の手番で取り込む"""
    reader = _reader_on(monkeypatch, _open(path), pale=False)
    grid = reader.read()
    near = reader.near_player_color()
    human = WHITE if near == BLACK else BLACK
    assert bw.import_next_player(grid, human, reader.last_mover_color()) == (near, "直前手の印から確定")


def test_unreadable_icons_leave_the_reader_without_a_color(monkeypatch):
    img = _open(_SELF_WHITE)
    draw = ImageDraw.Draw(img)
    for cx, cy in _icon_centers(img)[:2]:
        draw.ellipse((cx - 14, cy - 14, cx + 14, cy + 14), fill=(239, 239, 247))
    reader = _reader_on(monkeypatch, img, pale=True)
    reader.read()
    assert reader.player_icon_colors() == (None, None)
    assert reader.near_player_color() is None


# --- 次の対局（追記10 の張り直し）を実画面で通す ---


def _erase_stones(img, points, source_offsets):
    """石 (i, j) を、同じ行の空点の画素で上書きして消す（次の対局の序盤の盤を実画面から作る）"""
    from katrain.core.tsumego_capture import detect_wood_grid

    _size, xs, ys = detect_wood_grid(img, _wood_rect(img), [19])
    cell = (xs[-1] - xs[0]) / 18
    out = img.copy()
    for (i, j), dj in zip(points, source_offsets):
        dx = round(xs[j + dj] - xs[j])
        box = (round(xs[j] - cell / 2), round(ys[i] - cell / 2), round(xs[j] + cell / 2), round(ys[i] + cell / 2))
        patch = img.crop((box[0] + dx, box[1], box[2] + dx, box[3]))
        out.paste(patch, box[:2])
    return out


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_next_game_restarts_with_the_own_color(monkeypatch):
    """前の対局（自分が白・5子）を監視中に、アプリが次の対局（自分が白・相手の黒の初手1子）へ移る。

    次の対局の盤は実画面から石を4つ消して作る（帯の石アイコンはそのまま＝自分は白）。AppBoardReader の
    最新フレームから自分の色を読み、on_new_game まで本物で通す（BoardWatcher はフックだけ注入）
    """
    previous_game = _open(_SELF_WHITE)
    next_game = _erase_stones(previous_game, [(3, 2), (13, 2), (15, 3), (15, 16)], [2, 2, 2, -2])
    frames = [previous_game, previous_game] + [next_game] * bw.NEW_GAME_STABLE_FRAMES
    reader = _reader_on(monkeypatch, frames, pale=False)
    katrain_grid = reader.read()  # KaTrain 側は前の対局に追随済み
    assert _stones(katrain_grid) == _STONES[_SELF_WHITE]
    new_games = []
    watcher = BoardWatcher(
        capture_fn=reader.read,
        get_state_fn=lambda: WatchState(
            current_grid=katrain_grid,
            last_move=None,
            to_play=BLACK,  # 前の対局は相手（人間側＝黒）の手番で止まっている（AI の手番の周は reconcile が待つだけ）
            to_play_is_human=True,
            ai_can_respond=True,
            move_number=5,
            board_size=19,
        ),
        on_move=lambda *a: None,
        on_status=lambda *a: None,
        settings=WatchSettings(),
        clock=_Clock(),
        player_color_fn=reader.near_player_color,
        on_new_game=lambda grid, size, color: new_games.append((grid, size, color)),
    )
    for _ in range(1 + bw.NEW_GAME_STABLE_FRAMES):
        watcher.step()
    assert len(new_games) == 1
    grid, size, color = new_games[0]
    assert (size, color) == (19, WHITE)
    assert _stones(grid) == {(3, 15): BLACK}
    assert bw.import_next_player(grid, human_color=BLACK)[0] == WHITE  # KaTrain（白）の手番で取り込まれる
