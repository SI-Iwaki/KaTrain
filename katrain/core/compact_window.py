"""小窓（盤面監視用の小さい表示）の置き場所の計算と、窓まわりの Win32 呼び出し（Kivy 非依存）。

小窓は KaTrain の同じ窓を小さくして使う（spec 2026-12-22-compact-window-design.md）。ここには
(1) 対局アプリの窓を避けて置く場所を決める純関数 と (2) 作業領域・窓枠・キャプチャ除外の Win32 呼び出しだけを置く。

矩形はすべて画面座標の (left, top, right, bottom)。小窓の矩形は**見た目の外枠**（タイトルバー込み・影の余白なし）で
扱い、Kivy に渡すクライアント領域への変換は `frame_margins` で行う。
"""

import ctypes
import ctypes.wintypes
import sys

PAGE_REPORT = "report"  # 勝率グラフ＋評価レポート
PAGE_BOARD = "board"  # KaTrain の盤
PAGES = (PAGE_REPORT, PAGE_BOARD)

# 既定・最小の大きさ（クライアント領域・dp）。横は「空きがこれより狭ければ最小まで縮める」
PAGE_SIZES = {PAGE_REPORT: (272, 531), PAGE_BOARD: (400, 460)}
PAGE_MIN_SIZES = {PAGE_REPORT: (210, 419), PAGE_BOARD: (260, 320)}

WDA_NONE = 0x0
WDA_EXCLUDEFROMCAPTURE = 0x11
_DWMWA_EXTENDED_FRAME_BOUNDS = 9
_MONITOR_DEFAULTTONEAREST = 2
_SW_SHOWNOACTIVATE = 4


def other_page(page):
    """ショートカットで切り替わる先のページ"""
    return PAGE_REPORT if page == PAGE_BOARD else PAGE_BOARD


def overlap_area(a, b):
    """2つの矩形が重なる面積（どちらかが None なら 0）"""
    if a is None or b is None:
        return 0
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def contains(outer, inner):
    return outer[0] <= inner[0] and outer[1] <= inner[1] and inner[2] <= outer[2] and inner[3] <= outer[3]


def _place(left, top, width, height, area):
    """大きさを area に収めてから、はみ出さない位置へずらす"""
    width, height = min(width, area[2] - area[0]), min(height, area[3] - area[1])
    left = min(max(left, area[0]), area[2] - width)
    top = min(max(top, area[1]), area[3] - height)
    return (left, top, left + width, top + height)


def pick_rect(area, size, min_size, app=None, board=None, saved=None):
    """小窓の置き場所を決める。

    area=作業領域、size / min_size=(幅, 高さ)、app=対局アプリの窓、board=アプリの盤、saved=前回の矩形。

    1. 前回の場所が作業領域の中にあり、アプリの窓に掛からなければそのまま使う（ユーザーが動かした場所を尊重する）。
       3 の場合はどこに置いてもアプリの窓に掛かるので、盤に掛からなければ使う
    2. アプリの窓の右か左の空きに置く。両方に収まるなら右、片方だけならその側、どちらにも収まらなければ広い側へ
       最小の幅まで縮めて置く
    3. 横に空きが無い（アプリがほぼ全画面）なら、アプリの上に重ねて**盤に一番掛からない隅**に置く。
       盤の上には着手の輪が出るので隠さない。盤の位置が分からなければアプリの窓の右上
    """
    if saved is not None and contains(area, saved) and not overlap_area(saved, app):
        return tuple(saved)
    width, height = size
    if app is None:
        return _place(area[2] - width, area[1], width, height, area)
    gap_right, gap_left = area[2] - max(app[2], area[0]), min(app[0], area[2]) - area[0]
    no_side_room = max(gap_right, gap_left) < min_size[0]
    if no_side_room and saved is not None and contains(area, saved) and not overlap_area(saved, board):
        return tuple(saved)
    top = max(app[1], area[1])
    if gap_right >= width or (gap_right >= gap_left and gap_right >= min_size[0]):
        return _place(app[2], top, min(width, gap_right), height, area)
    if gap_left >= min_size[0]:
        width = min(width, gap_left)
        return _place(app[0] - width, top, width, height, area)
    if board is None:
        return _place(app[2] - width, top, width, height, area)
    candidates = []
    for w, h in (size, min_size):  # 元の大きさで盤を避けられるならそれ、だめなら最小の大きさでも試す
        for box in (app, area):
            for left in (box[2] - w, box[0]):
                for y in (box[1], box[3] - h):
                    candidates.append(_place(left, y, w, h, area))
    return min(candidates, key=lambda rect: overlap_area(rect, board))  # 同点は先に書いた候補（右上・元の大きさ）


def resize_beside(rect, size, area, app=None):
    """ページの切り替えで大きさだけ変える。アプリの窓に近い側の辺と上端を動かさない。

    左側に置いた小窓を左上基準で広げるとアプリの窓に掛かるので、アプリの左にいるときは右端を基準にする
    """
    width, height = size
    on_left = app is not None and rect[0] + rect[2] < app[0] + app[2]
    left = rect[2] - width if on_left else rect[0]
    return _place(left, rect[1], width, height, area)


def switch_rect(rect, size, min_size, area, app=None, board=None):
    """ページを切り替えたときの矩形。今の場所のまま大きさを変え、それでアプリの窓に新しく掛かるなら置き直す"""
    resized = resize_beside(rect, size, area, app)
    if overlap_area(resized, app) > overlap_area(rect, app):
        return pick_rect(area, size, min_size, app, board)
    return resized


def client_rect(outer, margins):
    """見た目の外枠 → クライアント領域の (left, top, 幅, 高さ)。margins は frame_margins の (左, 上, 右, 下)"""
    left, top = outer[0] + margins[0], outer[1] + margins[1]
    return left, top, max(1, outer[2] - margins[2] - left), max(1, outer[3] - margins[3] - top)


def outer_size(client_size, margins):
    return client_size[0] + margins[0] + margins[2], client_size[1] + margins[1] + margins[3]


def parse_saved_rect(value):
    """設定に残した矩形 [l, t, r, b] を検査して返す。壊れていれば None"""
    try:
        rect = tuple(int(v) for v in value)
    except (TypeError, ValueError):
        return None
    if len(rect) != 4 or rect[2] - rect[0] < 100 or rect[3] - rect[1] < 100:
        return None
    return rect


# --- Win32 ---
def available():
    return sys.platform == "win32"


_libs = None


def _user32():
    """型を付けた自前の user32。ctypes.windll は他のモジュール（Kivy など）と argtypes を共有してしまう"""
    global _libs
    if _libs is None:
        w = ctypes.wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
        user32.GetClientRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
        user32.ClientToScreen.argtypes = [w.HWND, ctypes.POINTER(w.POINT)]
        user32.MonitorFromRect.argtypes, user32.MonitorFromRect.restype = [ctypes.POINTER(w.RECT), w.DWORD], w.HANDLE
        user32.GetMonitorInfoW.argtypes = [w.HANDLE, ctypes.c_void_p]
        user32.SetWindowDisplayAffinity.argtypes, user32.SetWindowDisplayAffinity.restype = [w.HWND, w.DWORD], w.BOOL
        user32.IsZoomed.argtypes = user32.IsIconic.argtypes = [w.HWND]
        user32.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
        dwmapi = ctypes.WinDLL("dwmapi")
        dwmapi.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]
        _libs = user32, dwmapi
    return _libs[0]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.wintypes.DWORD),
        ("rcMonitor", ctypes.wintypes.RECT),
        ("rcWork", ctypes.wintypes.RECT),
        ("dwFlags", ctypes.wintypes.DWORD),
    ]


def _as_tuple(rect):
    return (rect.left, rect.top, rect.right, rect.bottom)


def work_area(rect):
    """rect に一番近いモニタの作業領域（タスクバーを除いた範囲）"""
    user32 = _user32()
    info = _MONITORINFO()
    info.cbSize = ctypes.sizeof(info)
    monitor = user32.MonitorFromRect(ctypes.byref(ctypes.wintypes.RECT(*map(int, rect))), _MONITOR_DEFAULTTONEAREST)
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        raise OSError("GetMonitorInfoW failed")
    return _as_tuple(info.rcWork)


def visible_rect(hwnd):
    """見た目の外枠。GetWindowRect は影の余白（左右下 7px 前後）を含むので DWM の値を使う"""
    user32 = _user32()
    rect = ctypes.wintypes.RECT()
    if _libs[1].DwmGetWindowAttribute(hwnd, _DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)) != 0:
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return _as_tuple(rect)


def frame_margins(hwnd):
    """見た目の外枠とクライアント領域の差 (左, 上, 右, 下)"""
    user32 = _user32()
    client, origin = ctypes.wintypes.RECT(), ctypes.wintypes.POINT(0, 0)
    user32.GetClientRect(hwnd, ctypes.byref(client))
    user32.ClientToScreen(hwnd, ctypes.byref(origin))
    outer = visible_rect(hwnd)
    return (
        origin.x - outer[0],
        origin.y - outer[1],
        outer[2] - origin.x - client.right,
        outer[3] - origin.y - client.bottom,
    )


def set_capture_excluded(hwnd, excluded):
    """画面キャプチャに写らない窓にする／戻す。成功したか（Windows 10 2004 未満は失敗する）"""
    return bool(_user32().SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE if excluded else WDA_NONE))


def is_maximized(hwnd):
    return bool(_user32().IsZoomed(hwnd))


def is_minimized(hwnd):
    return bool(_user32().IsIconic(hwnd))


def restore_without_focus(hwnd):
    """最小化を解いて見せる。対局アプリからフォーカスを奪わない（Kivy の Window.restore は奪う）"""
    _user32().ShowWindow(hwnd, _SW_SHOWNOACTIVATE)
