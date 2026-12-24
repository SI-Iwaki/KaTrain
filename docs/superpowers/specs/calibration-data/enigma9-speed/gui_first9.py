"""小窓で開始待ち -> 9路（13路・19路）の空の盤が出る -> 黒番の初手、までを本物の GUI と KataGo で測る（盤の読み取りだけ偽物）。

使い方: python gui_first9.py <katrain のルート> <一時フォルダ> <開始を押してから盤が出るまでの秒数> [<路数 9|13|19>]
設定は本物の config.json のコピーを一時フォルダで使う（書き戻さない）。KaTrain を閉じてから走らせる。
"""
import json, os, sys, tempfile, threading, time
REPO, WAIT, SIDE = sys.argv[1], float(sys.argv[3]), int(sys.argv[4]) if len(sys.argv) > 4 else 9; real = os.path.join(os.path.expanduser("~"), ".katrain"); tmp = tempfile.mkdtemp(prefix="gui_", dir=sys.argv[2]); os.makedirs(tmp + "/.katrain")
c = json.load(open(real + "/config.json", encoding="utf-8")); c["general"]["debug_level"] = 0
c["game"].update({"size": "19", "komi": 7.0, "handicap": 0, "rules": "chinese"}); c["ui_state"].update({"size": [900, 650], "left": 40, "top": 40})
for k in ("tsumego_capture", "board_watch", "tsumego_autoloop"): c[k]["enabled"] = False
c["board_watch"].update({"move_cursor": False, "highlight_ai_move": False, "overlay": "off"})
json.dump(c, open(tmp + "/.katrain/config.json", "w", encoding="utf-8"))
os.environ.update(USERPROFILE=tmp, HOME=tmp, KIVY_HOME=tmp + "/.kivy", KIVY_NO_ARGS="1"); sys.path.insert(0, REPO)
from kivy.clock import Clock
import katrain.core.ai as A
from katrain.__main__ import KaTrainApp
from katrain.core.constants import PLAYER_AI, PLAYER_HUMAN, PLAYING_NORMAL
from katrain.core.game import GameNode, Move
from katrain.gui.popups import NewGamePopup  # noqa: F401
assert os.path.normcase(os.path.abspath(A.__file__)).startswith(os.path.normcase(os.path.abspath(REPO)))
class Reader:
    window_title, size, shown = "none", SIDE, False
    def read(self):
        if not Reader.shown: raise ValueError("no board")
        return [["."] * SIDE for _ in range(SIDE)]
    def near_player_color(self): return "B"
    def player_icon_colors(self): return "B", "W"
    def board_screen_rect(self): return (0, 0, 9, 9)
    def __getattr__(self, name): return lambda *a, **k: None
class App(KaTrainApp):
    def on_start(self):
        super().on_start(); threading.Thread(target=self.tour, daemon=True).start()
    def tour(self):
        def ui(f):
            done = threading.Event(); Clock.schedule_once(lambda _dt: (f(), done.set())); assert done.wait(20)
        def wait(f, what, lim=40):
            t = time.time()
            while not f():
                time.sleep(0.005)
                if time.time() - t > lim: raise TimeoutError(what)
            return time.time() - t
        try:
            g = self.gui; wait(lambda: g.game is not None and g.game.root.analysis_complete, "start"); e = g.engine
            def setup(size, moves, strategy):
                Reader.shown = False
                ui(lambda: g._stop_board_watcher())
                ui(lambda: [g.update_player(bw, player_type=PLAYER_HUMAN, player_subtype=PLAYING_NORMAL) for bw in "BW"])
                root = GameNode(properties={"SZ": size, "RU": "chinese", "KM": 7.0}); node = root
                for bw, p in moves: node = node.play(Move.from_gtp(p, player=bw))
                ui(lambda: g._do_new_game(move_tree=root)); ui(lambda: g.game.set_current_node(node))
                ui(lambda: g.compact_panel.strategy.select_key(strategy)); wait(e.is_idle, "idle"); time.sleep(6)
            spawn, spawned = e._spawn, []
            e._spawn = lambda command: spawned.append(time.time()) or spawn(command)
            def again():
                ui(lambda: g._stop_board_watcher()); Reader.shown = False; wait(e.is_idle, "idle"); e.send_query({"action": "clear_cache"}, None, None); time.sleep(0.5)
            def first_move(label):
                ui(lambda: g.compact_panel.strategy.select_key("ai:enigma%dplus" % SIDE)); time.sleep(1.5)
                g("board-watch-wait", Reader, "test"); time.sleep(WAIT)
                before, buffer = g.game, e.nn_board_len; Reader.shown = True; t0 = time.time()
                wait(lambda: g.game is not before, "import"); t1 = time.time()
                wait(lambda: g.game.current_node.move is not None, "first move"); t2 = time.time()
                print("%s: buffer when the board appears %d, detect %.2f, first move %.2f (%s), engines started meanwhile %d" % (label, buffer, t1 - t0, t2 - t1, g.game.current_node.move.gtp(), sum(t > t0 for t in spawned)), flush=True)
            ui(lambda: g.compact_enter("report")); time.sleep(1.0)
            start = 13 if SIDE == 19 else 19  # 同じ路数の空の盤だと取り込みが起きない
            setup(start, [], "ai:enigma%dplus" % SIDE); first_move("empty %dx%d before" % (start, start))
            big = {9: 13, 13: 19, 19: 13}[SIDE]  # 9路・13路では、開いていると小さいバッファへ切り替えられない碁
            setup(big, [("B", "K10"), ("W", "D4"), ("B", "K4"), ("W", "D10")], "ai:enigma%dplus" % big); first_move("%dx%d game before" % (big, big))
            again(); first_move("next game, cache cleared")
            print("GUI OK", flush=True)
        except BaseException as ex: print("GUI FAIL", repr(ex), flush=True)
        Clock.schedule_once(lambda _dt: self.stop(), 0.3)
App().run()
