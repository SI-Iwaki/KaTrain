"""対局アプリの盤の真上に、地の見込み・死にそうな石・候補手の損失を描く（Windows 専用・Kivy 非依存）。

spec 2026-12-22-board-overlay-design.md。3つに分かれる:

- 印の決定と描画（純関数）: `overlay_marks` → `place_marks` → `render_bgra`
- `OverlayFeed`: 監視が読んだ盤と KaTrain の局面を突き合わせ、一致した局面の印だけを出す
- `BoardOverlay`: 盤全体の大きさの窓。クリック透過・画面キャプチャからの除外は `ScreenMarker` と同じ

座標はすべて (行, 列)・上が 0（`AppBoardReader` の観測グリッドと同じ）。KaTrain の座標（下が 0）は受け取る側で直す。
"""

import ctypes
import ctypes.wintypes
import functools
import os
import time
from typing import NamedTuple, Optional

from katrain.core.screen_marker import _MARKERS, ScreenMarker, _update_layered, load_font

OVERLAY_OFF, OVERLAY_ALL, OVERLAY_TERRITORY = "off", "all", "territory"
OVERLAY_MODES = (OVERLAY_OFF, OVERLAY_ALL, OVERLAY_TERRITORY)  # 切り替えの順

EMPTY = "."
OWNERSHIP_MIN = 0.3  # これより弱い見込みは描かない（序盤の盤が印だらけになる）
MAX_CANDIDATES = 8
AREA_RATIO, DEAD_RATIO = 0.34, 0.44  # 四角の一辺 ÷ セル幅（ownership が 1 のとき）
MOVE_RATIO = 0.92  # 丸の直径 ÷ セル幅（隣の交点に掛からない）
MOVE_ALPHA = 0.88
TEXT_RATIO = 0.42
BEST_EDGE_COLOR = (10, 200, 250)  # Theme.TOP_MOVE_BORDER_COLOR と同じ水色
SIDE_COLORS = {"B": (0, 0, 0), "W": (255, 255, 255)}
SUPERSAMPLE = 8

MISS_GRACE_SEC = 0.7  # 盤を読めない・一致しない状態がこれだけ続いたら消す（石が動く間のちらつき防止）
MISS_GRACE_COUNT = 2
REDRAW_MIN_SEC = 0.25  # 同じ局面の描き直しの間隔（解析の途中結果は頻繁に届く）


def overlay_mode(cfg):
    """設定 board_watch.overlay。未知の値は「なし」"""
    mode = (cfg or {}).get("overlay")
    return mode if mode in OVERLAY_MODES else OVERLAY_OFF


def next_overlay_mode(mode):
    index = OVERLAY_MODES.index(mode) if mode in OVERLAY_MODES else 0
    return OVERLAY_MODES[(index + 1) % len(OVERLAY_MODES)]


# --- 印の決定（純関数） ---
class Candidate(NamedTuple):
    row: int
    col: int
    loss: float  # 目。負（予想より良い手）は 0 として描く
    visits: int
    best: bool


class AreaMark(NamedTuple):
    row: int
    col: int
    side: str  # "B" / "W" ＝そこを取りそうな側
    strength: float  # 0〜1
    on_stone: bool  # 死にそうな石の上


class MoveMark(NamedTuple):
    row: int
    col: int
    text: str
    color: tuple
    best: bool


def loss_text(loss):
    loss = max(0.0, loss)
    if loss < 0.05:
        return "0"
    return f"-{loss:.0f}" if loss >= 9.95 else f"-{loss:.1f}"


def overlay_marks(grid, ownership, candidates, color_fn, min_visits=0, plain_points=(), no_dead_points=(), keep=()):
    """描く印の一覧。

    grid: 観測した盤（"." / "B" / "W"）。ownership: 上の行から並んだ size² 個の値（黒の地が正）or None。
    candidates: Candidate の列（最善から順）。color_fn(loss) -> RGB。
    plain_points: 字のある輪が出ている点＝数字を省く。no_dead_points: 死に石の印を付けない点。
    keep: 上位 MAX_CANDIDATES 手に入らなくても描く点（AI の決定手）
    """
    size = len(grid)
    moves = {}
    for c in candidates:
        if len(moves) >= MAX_CANDIDATES and (c.row, c.col) not in keep:
            continue
        if grid[c.row][c.col] != EMPTY or not (c.best or c.visits >= min_visits):
            continue
        text = "" if (c.row, c.col) in plain_points else loss_text(c.loss)
        moves[c.row, c.col] = MoveMark(c.row, c.col, text, tuple(color_fn(max(0.0, c.loss))), c.best)
    marks = []
    if ownership is not None and len(ownership) == size * size:
        for row in range(size):
            for col in range(size):
                value = ownership[row * size + col]
                if abs(value) < OWNERSHIP_MIN or (row, col) in moves or (row, col) in plain_points:
                    continue
                side, stone = "B" if value > 0 else "W", grid[row][col]
                if stone == side or (stone != EMPTY and (row, col) in no_dead_points):
                    continue  # 生きている石には何も描かない
                marks.append(AreaMark(row, col, side, min(1.0, abs(value)), stone != EMPTY))
    return marks + list(moves.values())


# --- 配置と描画（純関数） ---
class Sprite(NamedTuple):
    """1つの印の絵。同じ絵は使い回す（_sprite のキャッシュのキー）"""

    size: int
    color: tuple
    text: Optional[str]  # None ＝四角、文字列 ＝丸
    best: bool = False


class Picture(NamedTuple):
    left: int
    top: int
    width: int
    height: int
    items: tuple  # ((x, y, Sprite), ...) 絵の左上（窓の中の座標）


def place_marks(marks, points, cell):
    """印を画面の位置に置く。points[row][col] = 交点の画面座標 (x, y)。窓は端の交点の半セル外まで"""
    margin = cell / 2 + 1
    left, top = int(points[0][0][0] - margin), int(points[0][0][1] - margin)
    right, bottom = int(points[-1][-1][0] + margin) + 1, int(points[-1][-1][1] + margin) + 1
    items = []
    for mark in marks:
        x, y = points[mark.row][mark.col]
        if isinstance(mark, AreaMark):
            ratio = DEAD_RATIO if mark.on_stone else AREA_RATIO
            size = max(4, round(cell * ratio * mark.strength**0.5))
            sprite = Sprite(size, SIDE_COLORS[mark.side], None)
        else:
            sprite = Sprite(max(8, round(cell * MOVE_RATIO)), mark.color, mark.text, mark.best)
        items.append((round(x - left - sprite.size / 2), round(y - top - sprite.size / 2), sprite))
    return Picture(left, top, right - left, bottom - top, tuple(items))


def _with_text(img, text):
    """丸の中央に白い字（黒い縁つき）を書く。丸からはみ出す字は小さくする。フォントが無ければ字を省く"""
    from PIL import Image, ImageDraw

    size = img.width
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    stroke = max(1, round(size * 0.04))
    height = max(8, round(size / MOVE_RATIO * TEXT_RATIO))
    while True:
        font = load_font(height)
        if font is None:
            return img
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font, stroke_width=stroke)
        if right - left <= size or height <= 8:
            break
        height -= 1
    at = ((size - right - left) / 2, (size - bottom - top) / 2)
    draw.text(at, text, font=font, fill="white", stroke_width=stroke, stroke_fill="black")
    return Image.alpha_composite(img, layer)


@functools.lru_cache(maxsize=512)
def _sprite(sprite):
    """印の絵（事前乗算・B,G,R,A の順の PIL 画像）"""
    from PIL import Image, ImageChops, ImageDraw

    size = sprite.size
    if sprite.text is None:  # 四角。白黒どちらの盤面・石の上でも見えるように、逆の色で縁を付ける
        edge = tuple(255 - c for c in sprite.color)
        img = Image.new("RGBA", (size, size), (*edge, 215))
        img.paste((*sprite.color, 240), (1, 1, size - 1, size - 1))
    else:
        big = size * SUPERSAMPLE

        def disc(inset):
            mask = Image.new("L", (big, big), 0)
            low, high = inset * SUPERSAMPLE, big - 1 - inset * SUPERSAMPLE
            ImageDraw.Draw(mask).ellipse((low, low, high, high), fill=255)
            return mask.resize((size, size), Image.BOX)

        alpha = disc(0).point(lambda a: round(a * MOVE_ALPHA))
        if sprite.best:
            img = Image.new("RGBA", (size, size), (*BEST_EDGE_COLOR, 0))
            img.paste(sprite.color, (0, 0), disc(max(2, round(size * 0.09))))
        else:
            img = Image.new("RGBA", (size, size), (*sprite.color, 0))
        img.putalpha(alpha)
        if sprite.text:
            img = _with_text(img, sprite.text)
    r, g, b, a = img.split()
    return Image.merge("RGBA", (*(ImageChops.multiply(c, a) for c in (b, g, r)), a))


def render_bgra(picture):
    """窓全体の 32bit 事前乗算 BGRA。印は互いに重ならないので、できあがった絵を貼るだけ"""
    from PIL import Image

    canvas = Image.new("RGBA", (picture.width, picture.height), (0, 0, 0, 0))
    for x, y, sprite in picture.items:
        canvas.paste(_sprite(sprite), (x, y))
    return canvas.tobytes()


# --- 窓 ---
class BoardOverlay(ScreenMarker):
    """盤全体の大きさの透明な窓。show_picture / hide / close はどのスレッドから呼んでもよい"""

    def show_picture(self, picture):
        with self._lock:
            if self._closed or picture == self._target:
                return
            self._target = picture
        self._kick()

    def _apply(self):
        with self._lock:
            picture = self._target
        if not self.capture_excluded:
            picture = None  # 写り込むと監視が石を読み違える
        user32, hwnd = ctypes.windll.user32, self._hwnd
        if picture is None:
            if self._applied is not None:
                user32.ShowWindow(hwnd, 0)  # SW_HIDE
            self._applied = None
            return
        if picture == self._applied:
            return
        try:
            _update_layered(hwnd, picture.left, picture.top, picture.width, render_bgra(picture), picture.height)
        except Exception as e:
            self._log(f"board_overlay: 描画に失敗しました: {e!r}")
            return
        if self._applied is None:
            user32.ShowWindow(hwnd, 8)  # SW_SHOWNA（フォーカスを奪わない）
        _place_below_own_windows(hwnd)
        self._applied = picture


_typed_user32 = None


def _overlay_user32():
    """型を付けた自前の user32（ctypes.windll は他のモジュールと argtypes を共有する）"""
    global _typed_user32
    if _typed_user32 is None:
        w = ctypes.wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetTopWindow.argtypes, user32.GetTopWindow.restype = [w.HWND], w.HWND
        user32.GetWindow.argtypes, user32.GetWindow.restype = [w.HWND, w.UINT], w.HWND
        user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        user32.IsWindowVisible.argtypes = [w.HWND]
        user32.GetWindowLongW.argtypes, user32.GetWindowLongW.restype = [w.HWND, ctypes.c_int], w.LONG
        user32.SetWindowPos.argtypes = [w.HWND, w.HWND, *[ctypes.c_int] * 4, w.UINT]
        _typed_user32 = user32
    return _typed_user32


def _place_below_own_windows(hwnd):
    """輪と小窓のすぐ下へ置く（輪の字を隠さない）。どちらも無ければ最前面。

    最前面の窓のいちばん下には置かない: 対局アプリが「常に手前」だとアプリの下に隠れる（実測 2026-12-22）
    """
    user32 = _overlay_user32()
    own_pid, pid = os.getpid(), ctypes.wintypes.DWORD()
    lowest, other = None, user32.GetTopWindow(None)
    for _ in range(1000):  # 走査中に並びが変わっても終わるように
        if not other or not user32.GetWindowLongW(other, -20) & 0x8:  # GWL_EXSTYLE / WS_EX_TOPMOST
            break
        if other != hwnd:
            user32.GetWindowThreadProcessId(other, ctypes.byref(pid))
            # 隠れている輪も数える（次に出たとき重ね描きの下にならない）
            if pid.value == own_pid and (other in _MARKERS or user32.IsWindowVisible(other)):
                lowest = other
        other = user32.GetWindow(other, 2)  # GW_HWNDNEXT
    user32.SetWindowPos(hwnd, lowest or -1, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)  # HWND_TOPMOST / NOSIZE | NOMOVE | NOACTIVATE


# --- 監視との接続 ---
class OverlayFeed:
    """監視の1周ごとに、アプリの盤と一致する局面の印を出す（監視スレッドで動く）。

    使い方: 監視の capture_fn に `capture` を渡し、局面のスナップショットを作った直後に
    `sync([(ノード, 盤), ...])` を呼ぶ。観測した盤と一致した最初のノードを描く。

    marks_fn(node, grid) -> 印の一覧。mode_fn() -> OVERLAY_*。
    ここで起きた例外は監視に伝えない（記録して、次の周でやり直す）。
    """

    def __init__(self, reader, view, marks_fn, mode_fn, clock=time.monotonic, log=None):
        self._reader = reader
        self._view = view
        self._marks_fn = marks_fn
        self._mode_fn = mode_fn
        self._clock = clock
        self._log = log or (lambda message: None)
        self._observed = None
        self._shown = None  # 描いてある (ノード, 盤, 座標の組)
        self._dirty = False
        self._drawn_at = self._matched_at = float("-inf")
        self._misses = 0
        self._last_error = None

    def capture(self):
        self._observed = None
        try:
            self._observed = self._reader.read()
        except Exception:
            self._miss()
            raise
        return self._observed

    def mark_dirty(self):
        """解析が届いた・設定が変わった。次の周で描き直す（どのスレッドから呼んでもよい）"""
        self._dirty = True

    def sync(self, positions):
        try:
            self._sync(positions)
        except Exception as e:
            self._dirty = True
            if repr(e) != self._last_error:  # 毎周同じ行を書かない
                self._last_error = repr(e)
                self._log(f"board_overlay: 重ね描きを更新できません: {e!r}")

    def close(self):
        self._view.close()

    def _sync(self, positions):
        observed = self._observed
        if self._mode_fn() == OVERLAY_OFF:
            self._hide()
            return
        node = next((n for n, grid in positions if n is not None and grid is not None and grid == observed), None)
        layout = self._reader.screen_points() if node is not None and observed is not None else None
        if layout is None:
            self._miss()
            return
        now = self._clock()
        self._matched_at, self._misses = now, 0
        points, cell = layout
        shown = (node, observed, points)
        same = self._shown is not None and self._shown[0] is node and self._shown[1:] == shown[1:]
        if same and (not self._dirty or now - self._drawn_at < REDRAW_MIN_SEC):
            return
        self._dirty = False  # 計算より先に下ろす＝計算中に届いた解析を取りこぼさない
        self._view.show_picture(place_marks(self._marks_fn(node, observed), points, cell))
        self._shown, self._drawn_at = shown, now

    def _miss(self):
        self._misses += 1
        if self._misses >= MISS_GRACE_COUNT and self._clock() - self._matched_at >= MISS_GRACE_SEC:
            self._hide()

    def _hide(self):
        self._shown = None
        self._view.hide()
