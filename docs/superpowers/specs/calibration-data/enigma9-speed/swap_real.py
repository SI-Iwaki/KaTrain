import os, sys, time, subprocess
os.environ["KIVY_NO_ARGS"] = "1"; os.environ["KIVY_NO_CONSOLELOG"] = "0"
sys.path.insert(0, os.getcwd())
from katrain.core.engine import KataGoEngine
from katrain.core.game import Game, GameNode, Move
from katrain_debug.katrain_stub import KaTrainStub
stub = KaTrainStub(os.path.expanduser("~/.katrain/config.json"), debug_level=0, quiet=True)
errs = []; stub.log = lambda m, level=0, _e=errs: _e.append(m) if level == -1 else None
nproc = lambda: subprocess.run(["tasklist", "/fi", "imagename eq katago.exe", "/nh"], capture_output=True).stdout.count(b"katago.exe")
E = KataGoEngine(stub, stub.config("engine"))
new = lambda size: Game(stub, E, move_tree=GameNode(properties={"SZ": size, "RU": "chinese", "KM": 7.0}))
def wait(f, lim=40):
    t = time.time()
    while not f():
        time.sleep(0.005); E.check_alive(exception_if_dead=True); assert time.time() - t < lim, "timeout"
    return time.time() - t
g = new(9); print("boot+first 9x9 (19 buffer) %.1fs" % wait(lambda: g.root.analysis_complete))
E.prefer_board_len(9); t0 = time.time(); n = 0; lat = []
while E.nn_board_len != 9:                       # 準備中も答え続ける
    g.play(Move.from_gtp("ABCDEFGHJ"[n % 9] + str(1 + n // 9), player="BW"[n % 2])); n += 1
    lat.append(wait(lambda: g.current_node.analysis_complete)); time.sleep(0.05)
print("swapped after %.1fs, %d analyses served meanwhile, max latency %.2fs, procs=%d" % (time.time() - t0, n, max(lat), nproc()))
for _ in range(3):
    g.play(Move.from_gtp("ABCDEFGHJ"[n % 9] + str(1 + n // 9), player="BW"[n % 2])); n += 1
    print("  9 buffer latency %.2fs" % wait(lambda: g.current_node.analysis_complete))
E.on_new_game(); g = new(19); print("19x19 on demand: %.1fs, buffer=%d procs=%d" % (wait(lambda: g.root.analysis_complete), E.nn_board_len, nproc()))
E.prefer_board_len(9); wait(lambda: E.nn_board_len == 9); E.prefer_board_len(None); time.sleep(3.0); E.on_new_game(); g = new(19); print("19x19 while 19 is being prepared (3s in): %.1fs, buffer=%d procs=%d" % (wait(lambda: g.root.analysis_complete), E.nn_board_len, nproc()))
E.prefer_board_len(9); time.sleep(0.5); E.prefer_board_len(None); time.sleep(1.5); print("cancelled: buffer=%d procs=%d standby=%s" % (E.nn_board_len, nproc(), E._standby_len))
E.prefer_board_len(9); wait(lambda: E.nn_board_len == 9); E.restart(); g = (E.on_new_game(), new(9))[1]; wait(lambda: g.root.analysis_complete); print("restart keeps buffer", E.nn_board_len, "procs", nproc())
E.prefer_board_len(None); time.sleep(0.3); E.shutdown(finish=False); time.sleep(1.0); print("after shutdown procs", nproc()); print("errors:", errs)
