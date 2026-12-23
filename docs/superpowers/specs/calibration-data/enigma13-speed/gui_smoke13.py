import json, os, sys, tempfile, threading, time
REPO = sys.argv[1]; real = os.path.join(os.path.expanduser("~"), ".katrain"); tmp = tempfile.mkdtemp(prefix="gui_", dir=sys.argv[2]); os.makedirs(tmp + "/.katrain")
c = json.load(open(real + "/config.json", encoding="utf-8")); c["general"]["debug_level"] = 0
c["game"].update({"size": "19", "komi": 6.5, "handicap": 0, "rules": "japanese"}); c["ui_state"].update({"size": [900, 650], "left": 40, "top": 40})
for k in ("tsumego_capture", "board_watch", "tsumego_autoloop"): c[k]["enabled"] = False
json.dump(c, open(tmp + "/.katrain/config.json", "w", encoding="utf-8"))
os.environ.update(USERPROFILE=tmp, HOME=tmp, KIVY_HOME=tmp + "/.kivy", KIVY_NO_ARGS="1"); sys.path.insert(0, REPO)
from kivy.clock import Clock
from katrain.__main__ import KaTrainApp
from katrain.core.constants import PLAYER_AI, PLAYER_HUMAN, PLAYING_NORMAL
from katrain.core.game import GameNode, Move
from katrain.gui.popups import NewGamePopup  # noqa: F401
class App(KaTrainApp):
    def on_start(self):
        super().on_start(); threading.Thread(target=self.tour, daemon=True).start()
    def tour(self):
        def ui(f):
            done = threading.Event(); Clock.schedule_once(lambda _dt: (f(), done.set())); assert done.wait(20)
        def wait(f, what, lim=40):
            t = time.time()
            while not f():
                time.sleep(0.02)
                if time.time() - t > lim: raise TimeoutError(what)
            return time.time() - t
        try:
            g = self.gui; wait(lambda: g.game is not None and g.game.root.analysis_complete, "start"); e = g.engine; print("start buffer", e.nn_board_len, flush=True)
            def players(ai):
                g.update_player("B", player_type=PLAYER_HUMAN, player_subtype=PLAYING_NORMAL); g.update_player("W", player_type=PLAYER_AI, player_subtype=ai)
            ui(lambda: players("ai:enigma13plus")); print("13x13 buffer after %.1fs (empty 19x19 board on screen)" % wait(lambda: e.nn_board_len == 13, "to 13"), flush=True)
            ui(lambda: g._do_new_game(move_tree=GameNode(properties={"SZ": 13, "RU": "chinese", "KM": 7.0}))); ui(lambda: g.play_mode.switch_ui_mode() if g.play_analyze_mode != "play" else None)
            wait(lambda: g.game.root.analysis_complete, "13x13 root"); print("13x13 game buffer", e.nn_board_len, flush=True)
            for p in ("G7", "D4", "K10"):
                n = len(g.game.current_node.nodes_from_root); ui(lambda: g("play", Move.from_gtp(p).coords))
                t = wait(lambda: len(g.game.current_node.nodes_from_root) == n + 2, "AI reply to " + p); print("  %s -> %s %.2fs" % (p, g.game.current_node.move.gtp(), t), flush=True); time.sleep(1.5)
            print("buffer during the game", e.nn_board_len, flush=True)
            ui(lambda: players("ai:human")); print("back to 19 after %.1fs" % wait(lambda: e.nn_board_len == 19, "to 19"), flush=True)
            ui(lambda: g._do_new_game(move_tree=GameNode(properties={"SZ": 19, "RU": "japanese", "KM": 6.5}))); print("19x19 root %.2fs" % wait(lambda: g.game.root.analysis_complete, "19 root"), flush=True)
            ui(lambda: [g.update_player(bw, player_type=PLAYER_HUMAN, player_subtype=PLAYING_NORMAL) for bw in "BW"]); ui(lambda: g._do_new_game()); ui(lambda: g.compact_enter("report")); time.sleep(1.0)
            ui(lambda: g.compact_panel.strategy.select_key("ai:enigma13plus")); print("compact: strategy chosen, AI=%s, 13 after %.1fs" % ([i.ai for i in g.players_info.values()], wait(lambda: e.nn_board_len == 13, "compact 13")), flush=True)
            ui(lambda: g.compact_exit()); print("compact closed: 19 after %.1fs" % wait(lambda: e.nn_board_len == 19, "compact 19"), flush=True)
            print("GUI OK", flush=True)
        except BaseException as ex: print("GUI FAIL", repr(ex), flush=True)
        Clock.schedule_once(lambda _dt: self.stop(), 0.3)
App().run()
