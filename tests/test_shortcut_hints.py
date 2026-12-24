"""画面に出すショートカットの一覧。Kivy の窓は作らず、文字を作る関数と、本体の登録表・Theme との食い違いだけを検査する"""

import os
import re

os.environ.setdefault("KIVY_NO_ARGS", "1")

import pytest

from katrain.gui.theme import Theme
from katrain.gui.widgets.shortcut_hints import GLOBAL_HINTS, LOCAL_HINTS, hint_text
from tests.test_global_hotkeys import REMAPPED, ROOT, Host


def registered(**overrides):
    """本体の登録表を実際に通した {動作: キー}"""
    host, seen = Host(**overrides), {}
    host._global_hotkey_loop = lambda hotkeys: seen.update({h[4]: h[1] for h in hotkeys})
    host._setup_global_hotkeys()
    return seen


def plain(hotkeys, view):
    text = re.sub(r"\[/?color[^\]]*\]", "", hint_text(lambda key: key.split(":")[1], hotkeys, view))
    return text.replace(chr(0xA0), " ")


@pytest.mark.skipif(os.name != "nt", reason="Windows 専用機能")
def test_every_registered_hotkey_has_a_hint():
    assert set(registered()) == {action for action, _label in GLOBAL_HINTS}


@pytest.mark.skipif(os.name != "nt", reason="Windows 専用機能")
def test_remapped_keys_are_shown_as_configured():
    text = plain(registered(tsumego_capture=REMAPPED), "full")
    assert text.startswith("Ctrl+Alt +  D watch  S compact  E overlay")
    assert "Z tsumego  X tsumego-attack  C tsumego-defend  V tsumego-noframe  A autoloop" in text
    assert "F4" not in text


@pytest.mark.skipif(os.name != "nt", reason="Windows 専用機能")
def test_default_function_keys_keep_their_modifier():
    text = plain(registered(), "full")
    assert "  F4 tsumego  " in text and "Shift+F4 tsumego-attack" in text


def test_unregistered_keys_are_not_shown():
    assert "watch" not in plain({}, "full") and "Ctrl" not in plain({}, "full")


def test_compact_views_show_only_what_works_there():
    keys = {("_board_watch_trigger", ()): "ctrl+alt+d", ("_autoloop_trigger", ()): "ctrl+alt+a"}
    assert plain(keys, "report") == "Ctrl+Alt+D watch  |  F12 full"
    assert "\nE hints  T territory" in plain(keys, "board")
    assert plain(keys, "") == ""


def test_local_keys_match_the_theme():
    keys = {label.split(":")[1]: key for view in LOCAL_HINTS.values() for key, label in view}
    toggles = ("SHOW_CHILDREN", "EVAL", "HINTS", "POLICY", "OWNERSHIP")  # 画面の並び順
    assert keys["toggles"].lower().split() == [getattr(Theme, f"KEY_ANALYSIS_CONTROLS_{t}") for t in toggles]
    assert keys["hints"].lower() == Theme.KEY_ANALYSIS_CONTROLS_HINTS
    assert keys["territory"].lower() == Theme.KEY_ANALYSIS_CONTROLS_OWNERSHIP
    assert keys["ai-move"].lower() in Theme.KEY_AI_MOVE
    assert keys["report"].lower() == Theme.KEY_REPORT_POPUP
    assert keys["ai-settings"].lower() == Theme.KEY_AI_POPUP
    assert keys["settings"].lower() == Theme.KEY_CONFIG_POPUP
    assert keys["zen"].lower() in Theme.KEY_ZEN and keys["full"].lower() in Theme.KEY_ZEN


@pytest.mark.parametrize("lang", ["en", "jp"])
def test_labels_are_translated(lang):
    path = os.path.join(ROOT, "i18n", "locales", lang, "LC_MESSAGES", "katrain.po")
    with open(path, encoding="utf-8") as f:
        po = f.read()
    labels = [label for _a, label in GLOBAL_HINTS] + [label for v in LOCAL_HINTS.values() for _k, label in v]
    assert all(po.count(f'msgid "{label}"') == 1 for label in labels)
