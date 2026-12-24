"""画面に常に出すショートカットの一覧（全体表示の最下段と、小窓のボタンの下）。

出す機能と順番は下の表だけで決まる。グローバルホットキーは設定で変えられるので、キーの文字は書かず、
実際に登録できたもの（`KaTrainGui.global_hotkeys`）から作る＝押しても効かないキーは出ない。
"""

from kivy.lang import Builder
from kivy.uix.label import Label

from katrain.gui.theme import Theme

_NBSP = chr(0xA0)  # Kivy が改行しない空白。「キー 機能」の途中で折り返さないために使う

# グローバルホットキー: (_setup_global_hotkeys が登録する動作, 訳文のキー)。よく使う順
GLOBAL_HINTS = (
    (("_board_watch_trigger", ()), "shortcut:watch"),
    (("_compact_trigger", ()), "shortcut:compact"),
    (("_overlay_trigger", ()), "shortcut:overlay"),
    (("_spectate_trigger", ()), "shortcut:spectate"),
    (("_tsumego_capture_trigger", (None, False)), "shortcut:tsumego"),
    (("_tsumego_capture_trigger", (True, False)), "shortcut:tsumego-attack"),
    (("_tsumego_capture_trigger", (False, False)), "shortcut:tsumego-defend"),
    (("_tsumego_capture_trigger", (None, True)), "shortcut:tsumego-noframe"),
    (("_autoloop_trigger", ()), "shortcut:autoloop"),
)
COMPACT_GLOBAL = ("shortcut:watch", "shortcut:compact", "shortcut:overlay")  # 小窓は狭いので監視に使うものだけ

# KaTrain が前面のときだけ効くキー: (表示するキー, 訳文のキー)。Theme.KEY_* と合わせる（テストが照合する）
LOCAL_HINTS = {
    "full": (
        ("Q W E R T", "shortcut:toggles"),
        ("Enter", "shortcut:ai-move"),
        ("F3", "shortcut:report"),
        ("F7", "shortcut:ai-settings"),
        ("F8", "shortcut:settings"),
        ("F12", "shortcut:zen"),
    ),
    "report": (("F12", "shortcut:full"),),
    "board": (("E", "shortcut:hints"), ("T", "shortcut:territory"), ("F12", "shortcut:full")),
}


def _hex(color):
    return "".join(f"{round(c * 255):02x}" for c in color[:3])


def _entry(key, label):
    key = key.replace(" ", _NBSP)
    return f"[color=#{_hex(Theme.PLAY_ANALYZE_TAB_COLOR)}]{key}[/color]{_NBSP}{label.replace(' ', _NBSP)}"


def split_key(spec):
    """「ctrl+alt+d」→ (「Ctrl+Alt」, 「D」)"""
    *mods, key = [part.capitalize() for part in spec.replace(" ", "").split("+") if part]
    return "+".join(mods), key


def hint_text(translate, hotkeys, view):
    """一覧の文字（Kivy のマークアップ）。view は "full" / "report" / "board"、小窓でないときの "" は空文字。

    同じ修飾キーのホットキーは「Ctrl+Alt + D 監視  S 小窓…」とまとめる（1つずつ書くと狭い窓に収まらない）
    """
    if view not in LOCAL_HINTS:
        return ""
    groups = {}
    for action, label in GLOBAL_HINTS:
        if action in hotkeys and (view == "full" or label in COMPACT_GLOBAL):
            mods, key = split_key(hotkeys[action])
            groups.setdefault(mods, []).append((key, translate(label)))
    parts = []
    for mods, entries in groups.items():
        if mods and len(entries) > 1:
            parts.append("  ".join([f"{mods}{_NBSP}+"] + [_entry(*e) for e in entries]))
        else:
            parts.append("  ".join(_entry(f"{mods}+{key}" if mods else key, label) for key, label in entries))
    local = "  ".join(_entry(key, translate(label)) for key, label in LOCAL_HINTS[view])
    if not parts:
        return local
    # Ctrl+Alt が要るキーと要らないキーを見分けられるように分ける（盤のページでは E が両方にある）
    return "  ".join(parts) + ("  |  " if view == "report" else "\n") + local


class ShortcutHints(Label):
    hint_text = staticmethod(hint_text)


Builder.load_string("""
#:import Theme katrain.gui.theme.Theme
#:import i18n katrain.core.lang.i18n

<ShortcutHints>:
    markup: True
    size_hint_y: None
    height: self.texture_size[1] + dp(4) if self.text else 0
    text_size: self.width - dp(8), None
    font_name: i18n.font_name
    font_size: sp(12)
    halign: 'left'
    valign: 'middle'
    color: Theme.MENU_ITEM_SHORTCUT_COLOR
    canvas.before:
        Color:
            rgba: Theme.BACKGROUND_COLOR
        Rectangle:
            pos: self.pos
            size: self.size
""")
