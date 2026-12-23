"""グローバルホットキーの重複（2026-12-23: 重ね描きの既定キーが、割り当て直した詰碁キャプチャと同じだった）。

katrain/__main__.py は import するとアプリが起動するので、登録表を作るメソッドだけを取り出して動かす。
"""

import ast
import json
import os
import re
import sys
import textwrap
import types

import pytest

from katrain.core.constants import OUTPUT_ERROR, OUTPUT_INFO

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "katrain")
# マニュアル 07 に載せている、詰碁キャプチャの割り当て直し
REMAPPED = {
    "hotkey": "ctrl+alt+z",
    "hotkey_attack": "ctrl+alt+x",
    "hotkey_defend": "ctrl+alt+c",
    "hotkey_noframe": "ctrl+alt+v",
}


class Host:
    _TSUMEGO_HOTKEY_ID = 1
    _HOTKEY_MODS = {"alt": 1, "ctrl": 2, "shift": 4}
    _HOTKEY_NAMED_KEYS = {}

    def __init__(self, **overrides):
        with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
            self._config = json.load(f)
        for section in ("tsumego_capture", "board_watch", "tsumego_autoloop"):
            self._config[section] = {**self._config[section], "enabled": True, **overrides.get(section, {})}
        self.errors, self.registered = [], None

    def __getattr__(self, name):
        if name.endswith("_trigger"):
            return lambda *args: None
        raise AttributeError(name)

    def log(self, message, level=OUTPUT_INFO):
        if level == OUTPUT_ERROR:
            self.errors.append(message)

    def _global_hotkey_loop(self, hotkeys):
        self.registered = {spec: label for _id, spec, _mods, _vk, _action, label, _feature in hotkeys}


def _load(host_class):
    with open(os.path.join(ROOT, "__main__.py"), encoding="utf-8") as f:
        source = f.read()
    gui = next(n for n in ast.parse(source).body if isinstance(n, ast.ClassDef) and n.name == "KaTrainGui")

    class InlineThread:
        def __init__(self, target, args=(), daemon=None):
            self.start = lambda: target(*args)

    import ctypes

    namespace = {
        "sys": sys,
        "re": re,
        "ctypes": ctypes,
        "OUTPUT_ERROR": OUTPUT_ERROR,
        "OUTPUT_INFO": OUTPUT_INFO,
        "threading": types.SimpleNamespace(Thread=InlineThread),
    }
    for node in gui.body:
        if isinstance(node, ast.FunctionDef) and node.name in ("_parse_hotkey", "_setup_global_hotkeys"):
            decorators = "".join(f"@{ast.unparse(d)}\n" for d in node.decorator_list)
            exec(decorators + textwrap.dedent(ast.get_source_segment(source, node)), namespace)
            setattr(host_class, node.name, namespace[node.name])


_load(Host)
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows 専用機能")


@pytest.mark.parametrize("tsumego", [{}, REMAPPED], ids=["defaults", "remapped"])
def test_every_hotkey_is_registered_without_a_clash(tsumego):
    host = Host(tsumego_capture=tsumego)
    host._setup_global_hotkeys()
    assert host.errors == []
    assert len(host.registered) == 9 and host.registered["ctrl+alt+e"] == "重ね描きの切り替え"


def test_a_clash_inside_katrain_names_the_other_feature():
    host = Host(tsumego_capture=REMAPPED, board_watch={"overlay_hotkey": "Ctrl+Alt+V"})
    host._setup_global_hotkeys()
    assert host.registered["ctrl+alt+v"].startswith("枠なし") and "Ctrl+Alt+V" not in host.registered
    (message,) = host.errors
    assert "枠なし" in message and "board_watch/overlay_hotkey" in message
