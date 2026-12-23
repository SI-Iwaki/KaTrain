"""本物の KataGo で 19 -> 13 -> 9 -> 13 -> 19 の切り替えを確かめる。使い方: python swap13.py"""

import os, subprocess, sys, time

os.environ["KIVY_NO_ARGS"] = "1"
sys.path.insert(0, os.getcwd())
from katrain.core.engine import KataGoEngine
from katrain.core.game import Game, GameNode
from katrain_debug.katrain_stub import KaTrainStub

stub = KaTrainStub(os.path.expanduser("~/.katrain/config.json"), debug_level=0, quiet=True)
errs = []
stub.log = lambda m, level=0: errs.append(m) if level == -1 else None
nproc = lambda: subprocess.run(["tasklist", "/fi", "imagename eq katago.exe", "/nh"], capture_output=True).stdout.count(
    b"katago.exe"
)
vram = lambda: int(
    subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True
    ).stdout
)
base, base_n = vram(), nproc()
E = KataGoEngine(stub, stub.config("engine"))


def wait(f, lim=40):
    t = time.time()
    while not f():
        time.sleep(0.005)
        E.check_alive(exception_if_dead=True)
        assert time.time() - t < lim, "timeout"
    return time.time() - t


def game(size):
    E.on_new_game()
    g = Game(stub, E, move_tree=GameNode(properties={"SZ": size, "RU": "chinese", "KM": 7.0}))
    t = wait(lambda: g.root.analysis_complete)
    return "%dx%d root %.1fs buffer=%d procs=%d" % (size, size, t, E.nn_board_len, nproc() - base_n)


def swap(side):
    E.prefer_board_len(side)
    peak, t = 0, time.time()
    while E.nn_board_len != (side or 19):
        peak = max(peak, vram() - base)
        assert time.time() - t < 40
    wait(E.is_idle)
    return "to %s: %.1fs, peak VRAM +%d MiB" % (side or 19, time.time() - t, peak)


print("start     ", game(19))
for side, size in ((13, 13), (9, 9), (13, 13), (None, 19)):
    print(swap(side), "|", game(size))
print(swap(13), "| straight to 19x19:", game(19))
print(swap(9))
E.prefer_board_len(13)
time.sleep(1.0)
print("9 -> 13x13 game 1 s after asking for 13:", game(13))
E.prefer_board_len(13)
time.sleep(1.0)
print("  1 s later: buffer=%d standby=%s procs=%d" % (E.nn_board_len, E._standby_len, nproc() - base_n), game(13))
E.shutdown(finish=False)
time.sleep(1.0)
print("after shutdown procs", nproc() - base_n, "errors", errs)
