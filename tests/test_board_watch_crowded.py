"""石で混んだ盤の格子線検出（櫛フィット＝第2段）のテスト（spec 2026-08-18-board-watch-design.md 追記16）。

tests/data/board_watch_fox19_crowded.png は 2026-11-20 の野狐の終局図（267 手・253 子）の盤だけの切り抜き。
この対局は 189 手目あたりで監視が盤を読めなくなり、止めて入れ直しても「木目盤の格子線を検出できません」で
始まらなかった。期待値の石の並びは分類結果を画像に重ねて目視で照合したもの。
"""

import os
import random

import pytest

import katrain.core.board_watch as bw
import katrain.core.tsumego_capture as tc

_DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
_CROWDED = os.path.join(_DATA_DIR, "board_watch_fox19_crowded.png")
_FOX_SPARSE = os.path.join(_DATA_DIR, "board_watch_fox19_1.png")
_WOOD19 = os.path.join(_DATA_DIR, "board_watch_wood19_before.png")
_WOOD13 = os.path.join(_DATA_DIR, "board_watch_wood13.png")
_WOOD9 = os.path.join(_DATA_DIR, "board_watch_wood9.png")
_SPARSE = [_FOX_SPARSE, _WOOD19, _WOOD13, _WOOD9]
_MISSING = not all(os.path.exists(p) for p in [_CROWDED] + _SPARSE)
pytestmark = pytest.mark.skipif(_MISSING, reason="スクショが未取得")

_EXPECTED_CROWDED = [
    ".B.W.BW..BBBW.W..W.",
    "BWB.BBWW.BWWWW.WWBW",  # (1, 0) は直前手の三角印つきの黒石
    "W.WBBBBWWBWBWBWWBB.",
    "WWWBWBWWBBBBBBWWB..",
    "WWWBWWWWB.B.BWWWBB.",
    "WBWBWBBWBBWBBBWBWB.",
    "BBBBW.WWWBWBBWWBW..",
    ".BBW.W.BWWWWWWBB...",
    "BBWWWBBBW...BWWB...",
    "BWW.WWB.BW.WBWBBBB.",
    "BW.WBBW.BWWWWWWWWB.",
    "W.W.WBB..BBWB...WWB",
    "..W.WB...BWWB.B..B.",
    "..WWB.....BBBB.BB.B",
    "...WB..B..BWWBWWWBB",
    "..WBBBB..W.BWW.WBWB",
    "..WBWWWB...BBW.WBWB",
    "..WW..WB.B.BW.W.BWW",
    "....WW.....BWW..W..",
]


def _open(path):
    from PIL import Image

    return Image.open(path).convert("RGB")


def _rows(grid):
    return ["".join(row) for row in grid]


def _recognize(img, sizes=tc.DEFAULT_BOARD_SIZES):
    size, xs, ys = tc.detect_wood_grid(img, tc.detect_wood_board(img), sizes)
    return size, tc.classify_wood_intersections(img, xs, ys), xs, ys


def _peak_fits(img):
    """第1段（ピーク列フィット）だけの結果 (縦, 横)"""
    col, row = tc._wood_line_profiles(img, tc.detect_wood_board(img))
    return tuple(tc._wood_fit_line_progression(tc._wood_line_peaks(p), tc.DEFAULT_BOARD_SIZES) for p in (col, row))


# ---------- 実画像（混んだ盤） ----------


def test_crowded_board_is_beyond_the_peak_fit():
    """原因の固定: 混んだ盤では「最大値の半分超」のピークが線本数の 6 割に届かず、第1段は両軸とも不成立"""
    img = _open(_CROWDED)
    col, row = tc._wood_line_profiles(img, tc.detect_wood_board(img))
    assert len(tc._wood_line_peaks(col)) < 19 * tc.WOOD_FIT_MIN_COVERAGE
    assert len(tc._wood_line_peaks(row)) < 19 * tc.WOOD_FIT_MIN_COVERAGE
    assert _peak_fits(img) == (None, None)


def test_crowded_board_is_read_by_the_comb_fit():
    size, grid, xs, ys = _recognize(_open(_CROWDED))
    assert size == 19
    assert _rows(grid) == _EXPECTED_CROWDED
    assert (xs[-1] - xs[0]) / 18 == pytest.approx(30.0, abs=0.1)
    assert (ys[-1] - ys[0]) / 18 == pytest.approx(30.0, abs=0.1)


def test_crowded_board_with_the_size_already_known():
    """監視中の測り直し（_recheck_board_rect）は盤サイズ1候補で呼ぶ"""
    size, grid, _xs, _ys = _recognize(_open(_CROWDED), [19])
    assert size == 19 and _rows(grid) == _EXPECTED_CROWDED
    with pytest.raises(tc.CaptureError):
        _recognize(_open(_CROWDED), [9, 13])


@pytest.mark.parametrize("scale", [0.8, 0.93, 1.23, 1.5])
def test_crowded_board_at_other_window_sizes(scale):
    """セル 24〜45px。間隔の探索の刻みが粗いと端の線でずれる＝縮尺を割り切れない値にして確かめる"""
    from PIL import Image

    img = _open(_CROWDED)
    side = round(img.size[0] * scale)
    size, grid, _xs, _ys = _recognize(img.resize((side, side), Image.BICUBIC))
    assert size == 19
    assert _rows(grid) == _EXPECTED_CROWDED


def test_crowded_board_rotated_and_mirrored():
    """縦横のプロファイルが入れ替わっても読める（線の隠れ方は軸ごとに違う）"""
    from PIL import Image

    img = _open(_CROWDED)
    n = 19
    rotated = [[_EXPECTED_CROWDED[j][n - 1 - i] for j in range(n)] for i in range(n)]  # ROTATE_90 は反時計回り
    mirrored = [row[::-1] for row in _EXPECTED_CROWDED]
    assert _rows(_recognize(img.transpose(Image.ROTATE_90))[1]) == _rows(rotated)
    assert _rows(_recognize(img.transpose(Image.FLIP_LEFT_RIGHT))[1]) == mirrored


def _reader_on(monkeypatch, img):
    from katrain.core.tsumego_capture import detect_board, detect_size_and_classify

    monkeypatch.setattr(
        bw,
        "_capture_api",
        lambda: (
            lambda _t: (100, 200, 100 + img.size[0], 200 + img.size[1]),
            lambda _r: img,
            detect_board,
            detect_size_and_classify,
        ),
    )
    return bw.AppBoardReader("対局室", [9, 13, 19])


def test_reader_starts_and_recovers_on_a_crowded_board(monkeypatch):
    """対局の途中から ON にしても読め、1回読み損ねて格子を忘れたあとも次の周で読み直せる。

    2026-11-20 の対局は、混んだ盤で1回読み損ねた瞬間に格子の再検出が通らなくなり、そこから復帰できなかった
    """
    reader = _reader_on(monkeypatch, _open(_CROWDED))
    assert _rows(reader.read()) == _EXPECTED_CROWDED
    assert reader.profile_name() == "fox" and reader.size == 19
    reader._forget_board_rect()  # 分類に失敗した周の後始末（AppBoardReader.read の except 節）と同じ状態
    reader._forget_frame()
    assert _rows(reader.read()) == _EXPECTED_CROWDED
    assert reader.screen_point(0, 0) is not None


# ---------- 石を合成して密度を上げた盤（第1段の結果が正解） ----------


def _clean_stone_patch(img, xs, ys, grid, color, half):
    """印の付いていない color の石の切り抜き（石の中の「逆の明るさ」の画素が最少の石）"""
    px = img.load()
    best = None
    reach = int(half * 0.6)
    for i, y in enumerate(ys):
        for j, x in enumerate(xs):
            if grid[i][j] != color:
                continue
            cx, cy = round(x), round(y)
            odd = 0
            for dy in range(-reach, reach + 1):
                for dx in range(-reach, reach + 1):
                    brightness = sum(px[cx + dx, cy + dy]) / 3
                    odd += (brightness > 200) if color == "B" else (brightness < 80)
            if best is None or odd < best[0]:
                best = (odd, cx, cy)
    _odd, cx, cy = best
    return img.crop((cx - half, cy - half, cx + half + 1, cy + half + 1))


def _densified(path, density, seed):
    """path の盤の空点に石を貼って密度 density にした画像と、元の格子線・期待する石の並び"""
    from PIL import Image, ImageDraw

    img = _open(path)
    size, grid, xs, ys = _recognize(img)  # 石の少ない元画像＝第1段で読める
    half = round((xs[-1] - xs[0]) / (size - 1) / 2)
    patches = {color: _clean_stone_patch(img, xs, ys, grid, color, half) for color in "BW"}
    mask = Image.new("L", patches["B"].size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, mask.size[0] - 1, mask.size[1] - 1), fill=255)
    rng = random.Random(seed)
    expected = [list(row) for row in grid]
    empties = [(i, j) for i in range(size) for j in range(size) if grid[i][j] == "."]
    rng.shuffle(empties)
    for i, j in empties[: max(0, int(size * size * density) - (size * size - len(empties)))]:
        color = rng.choice("BW")
        img.paste(patches[color], (round(xs[j]) - half, round(ys[i]) - half), mask)
        expected[i][j] = color
    return img, size, xs, ys, _rows(expected)


@pytest.mark.parametrize("path", _SPARSE)
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_densified_boards_keep_size_lines_and_stones(path, seed):
    """野狐 19 路・木目盤 19/13/9 路を 7 割 5 分まで石で埋めても、盤サイズ・線の位置・石の並びが変わらない"""
    img, size, xs, ys, expected = _densified(path, 0.75, seed)
    got_size, grid, got_xs, got_ys = _recognize(img)
    assert got_size == size
    assert max(abs(a - b) for a, b in zip(got_xs + got_ys, xs + ys)) < 1.0
    assert _rows(grid) == expected


def test_densified_boards_actually_reach_the_comb_fit():
    """上のテストが第2段を通っていること（第1段で読めてしまう密度なら回帰にならない）"""
    reached = 0
    for path in _SPARSE:
        img = _densified(path, 0.75, 0)[0]
        v_fit, h_fit = _peak_fits(img)
        reached += v_fit is None or h_fit is None or v_fit[0] != h_fit[0]
    assert reached >= 3


@pytest.mark.parametrize("path", _SPARSE)
def test_comb_fit_agrees_with_peak_fit_on_sparse_boards(path):
    """石の少ない盤では櫛フィットを直接呼んでも第1段と同じ線になる（本番では第1段が通るので呼ばれない）"""
    img = _open(path)
    col, row = tc._wood_line_profiles(img, tc.detect_wood_board(img))
    for profile, fit in zip((col, row), _peak_fits(img)):
        assert fit is not None
        size, positions = fit
        comb = tc._wood_comb_axis(profile, size)
        assert comb is not None
        assert max(abs(a - b) for a, b in zip(comb[1], positions)) < 0.5


# ---------- 偽の格子を受理しない ----------


def test_comb_rejects_double_spacing_on_19_lines():
    """19 本の線を 1 本おきに拾う 9 本の櫛（間隔が倍）は、線と線の中間に線があるので採らない"""
    profile = [0] * 560
    for k in range(19):
        profile[9 + 30 * k] = 60 if k % 3 else 150
    assert tc._wood_comb_axis(profile, 9) is None
    assert tc._wood_comb_axis(profile, 13) is None
    total, positions = tc._wood_comb_axis(profile, 19)
    assert positions == pytest.approx([9 + 30 * k for k in range(19)], abs=0.01)
    assert total == sum(profile)


def test_cross_check_separates_true_grid_from_shifted_grids():
    img = _open(_CROWDED)
    rect = tc.detect_wood_board(img)
    thin_v, thin_h = tc._wood_thin_masks(img, rect)
    _size, xs, ys = tc.detect_wood_grid(img, rect)
    lx = [x - rect[0] - tc.WOOD_EDGE_PAD for x in xs]
    ly = [y - rect[1] - tc.WOOD_EDGE_PAD for y in ys]
    empties = sum(row.count(".") for row in _EXPECTED_CROWDED)
    assert tc._wood_cross_counts(thin_v, thin_h, lx, ly) == (empties, 0)  # 空点はどれも腕が全部見える
    assert tc._wood_crosses_confirmed(thin_v, thin_h, lx, ly)
    gap = lx[1] - lx[0]
    for dx, dy in ((gap / 2, 0), (gap / 2, gap / 2), (3, 0), (4, 4)):
        assert not tc._wood_crosses_confirmed(thin_v, thin_h, [x + dx for x in lx], [y + dy for y in ly])
    assert not tc._wood_crosses_confirmed(thin_v, thin_h, lx[1:18:2], ly[1:18:2])  # 1 本おき＝9 路に見える櫛


def test_one_axis_from_the_peak_fit_pins_the_other():
    """片方の軸だけ第1段で決まっていたら、もう一方はその本数と間隔に合わせる。合わなければ両方捨てる"""
    img = _open(_CROWDED)
    rect = tc.detect_wood_board(img)
    thin_v, thin_h = tc._wood_thin_masks(img, rect)
    col, row = tc._wood_mask_profiles(thin_v, thin_h)
    _size, xs, ys = tc.detect_wood_grid(img, rect)
    lx = tuple(x - rect[0] - tc.WOOD_EDGE_PAD for x in xs)
    ly = tuple(y - rect[1] - tc.WOOD_EDGE_PAD for y in ys)
    v_fit, h_fit = tc._wood_fit_crowded(thin_v, thin_h, col, row, [9, 13, 19], (19, lx), None)
    assert v_fit == (19, lx)
    assert h_fit[0] == 19 and h_fit[1] == pytest.approx(ly, abs=0.5)
    v_fit, h_fit = tc._wood_fit_crowded(thin_v, thin_h, col, row, [9, 13, 19], None, (19, ly))
    assert h_fit == (19, ly)
    assert v_fit[0] == 19 and v_fit[1] == pytest.approx(lx, abs=0.5)
    shifted = tuple(x + 4 for x in lx)  # 第1段の結果が 4px ずれていたら検算で落ちる
    assert tc._wood_fit_crowded(thin_v, thin_h, col, row, [9, 13, 19], (19, shifted), None) == (None, None)


@pytest.mark.parametrize("covered", [0.3, 0.5, 0.7])
def test_partly_covered_crowded_board_is_not_read(covered):
    """盤の一部が別の画面で隠れたフレームは、もっともらしい格子に当てはめずに失敗させる"""
    from PIL import ImageDraw

    img = _open(_CROWDED)
    ImageDraw.Draw(img).rectangle((0, 0, img.size[0], int(img.size[1] * covered)), fill=(128, 128, 128))
    with pytest.raises(tc.CaptureError):
        _recognize(img)
    img = _open(_CROWDED)
    ImageDraw.Draw(img).rectangle((0, 0, int(img.size[0] * covered), img.size[1]), fill=(235, 215, 150))
    with pytest.raises(tc.CaptureError):
        _recognize(img)


def test_wood_coloured_screen_with_random_strokes_is_not_a_board():
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (600, 600), (235, 215, 150))
    draw = ImageDraw.Draw(img)
    rng = random.Random(1)
    for _ in range(400):
        x, y, length = rng.randrange(20, 580), rng.randrange(20, 580), rng.randrange(5, 60)
        draw.line((x, y, x + length, y) if rng.random() < 0.5 else (x, y, x, y + length), fill=(40, 40, 40))
    with pytest.raises(tc.CaptureError):
        _recognize(img)
