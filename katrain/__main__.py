"""isort:skip_file"""

# first, logging level lower
import os
import sys

# --compact: 小窓（盤面監視用の小さい表示）で起動する。Kivy は import 時に sys.argv を自分で解釈し、知らない
# オプションがあるとその場で終了するので、Kivy より先に抜き取る
COMPACT_LAUNCH = "--compact" in sys.argv[1:]
if COMPACT_LAUNCH:
    sys.argv.remove("--compact")

os.environ["KCFG_KIVY_LOG_LEVEL"] = os.environ.get("KCFG_KIVY_LOG_LEVEL", "warning")

from kivy.utils import platform as kivy_platform

if kivy_platform == "win":
    from ctypes import windll, c_int64

    if hasattr(windll.user32, "SetProcessDpiAwarenessContext"):
        windll.user32.SetProcessDpiAwarenessContext(c_int64(-4))

import kivy

kivy.require("2.0.0")

# next, icon
from katrain.core.utils import find_package_resource, PATHS, alt_pressed_alone
from kivy.config import Config

if kivy_platform == "macosx":
    ICON = find_package_resource("katrain/img/icon.icns")
else:
    ICON = find_package_resource("katrain/img/icon.ico")
Config.set("kivy", "window_icon", ICON)
Config.set("input", "mouse", "mouse,multitouch_on_demand")

# next, certificates on package builds https://github.com/sanderland/katrain/issues/414
if getattr(sys, "frozen", False):
    import ssl

    if ssl.get_default_verify_paths().cafile is None and hasattr(sys, "_MEIPASS"):
        os.environ["SSL_CERT_FILE"] = os.path.join(sys._MEIPASS, "certifi", "cacert.pem")


import ctypes
import re
import signal
import json
import threading
import traceback
from queue import Queue
import urllib3
import webbrowser
import time
import random
import glob

from kivy.base import ExceptionHandler, ExceptionManager
from kivy.app import App
from kivy.core.clipboard import Clipboard
from kivy.lang import Builder
from kivy.resources import resource_add_path
from kivy.uix.popup import Popup
from kivy.uix.screenmanager import Screen
from kivy.core.window import Window
from kivy.uix.widget import Widget
from kivy.resources import resource_find
from kivy.properties import BooleanProperty, NumericProperty, ObjectProperty, StringProperty
from kivy.clock import Clock
from kivy.metrics import dp
from katrain.core.ai import generate_ai_move, tsumego_book_status as compute_tsumego_book_status
from katrain.core.board_watch import (
    STATUS_WARN as BW_STATUS_WARN,
    apply_game_watch_flags,
    clear_game_watch_flags,
    engine_board_len,
)

from katrain.core.first_move_warmup import FirstMoveWarmer
from katrain.core.lang import DEFAULT_LANGUAGE, i18n
from katrain.core.constants import (
    OUTPUT_ERROR,
    OUTPUT_KATAGO_STDERR,
    OUTPUT_INFO,
    OUTPUT_DEBUG,
    OUTPUT_EXTRA_DEBUG,
    MODE_ANALYZE,
    HOMEPAGE,
    VERSION,
    STATUS_ERROR,
    STATUS_INFO,
    PLAYING_NORMAL,
    PLAYER_HUMAN,
    SGF_INTERNAL_COMMENTS_MARKER,
    MODE_PLAY,
    DATA_FOLDER,
    AI_DEFAULT,
    AI_TSUMEGO,
    AI_TSUMEGO_SOLVER,
)
from katrain.gui.popups import (
    ConfigTeacherPopup,
    ConfigTimerPopup,
    I18NPopup,
    SaveSGFPopup,
    ContributePopup,
    EngineRecoveryPopup,
)
from katrain.gui.sound import play_sound
from katrain.core.base_katrain import KaTrainBase
from katrain.core.engine import KataGoEngine
from katrain.core.contribute_engine import KataGoContributeEngine
from katrain.core.game import (
    Game,
    IllegalMoveException,
    KaTrainSGF,
    BaseGame,
    REGION_ANALYSIS_WIDE_ROOT_NOISE,
    region_analysis_extra_settings,
)
from katrain.core.sgf_parser import Move, ParseError
from katrain.gui.popups import ConfigPopup, LoadSGFPopup, NewGamePopup, ConfigAIPopup, SpectateInfoPopup
from katrain.gui import theme_manager
from katrain.gui.theme import Theme
from kivymd.app import MDApp

# used in kv
from katrain.gui.kivyutils import *
from katrain.gui.widgets import MoveTree, I18NFileBrowser, SelectionSlider, ScoreGraph  # noqa F401
from katrain.gui.badukpan import AnalysisControls, BadukPanControls, BadukPanWidget  # noqa F401
from katrain.gui.controlspanel import ControlsPanel  # noqa F401
from katrain.gui.widgets.compact_panel import CompactBar, CompactPanel  # noqa F401
from katrain.gui.compact_view import CompactViewMixin
from katrain.gui.overlay_view import BoardOverlayMixin


class KaTrainGui(CompactViewMixin, BoardOverlayMixin, Screen, KaTrainBase):
    """Top level class responsible for tying everything together"""

    zen = NumericProperty(0)
    tsumego_view = BooleanProperty(False)  # 詰碁専用表示: 右パネル+上部トグル非表示、下部ナビは残す
    tsumego_book_ready = BooleanProperty(False)  # 回答帳照合完了（Task 6 で kv バインディングが消費）
    tsumego_recording = BooleanProperty(False)  # 回答帳の記録モード中（ボタンは「この手順を保存」）
    # 回答帳の再生状況（"" = 回答帳に無い問題）。詰碁ビューでは右パネルのステータス欄が
    # 非表示なので、盤の上のバナー（kv の TsumegoBookBanner）で常時見えるようにする
    tsumego_book_status = StringProperty("")
    tsumego_banner_flash = StringProperty("")  # 同バナーへの一時メッセージ（保存完了など。空で解除）
    tsumego_banner_flash_kind = StringProperty("save")  # 一時メッセージの色（save / info / warn）
    # 盤面監視モードの状態（"" = OFF）。status は色トークン、detail は自由文の理由。
    # 既存の tsumego_book_status に相乗りできない（update_gui が毎回上書きする）し、
    # 既存バナーの status は i18n と色辞書の列挙キーなので可変文言を載せられない
    board_watch_status = StringProperty("")
    board_watch_detail = StringProperty("")
    # 観戦モード（spectate spec §4）の帯が読む状態: 観戦中か・自動反映 ON/OFF・帯の文言（手数・ルール・コミ・アゲハマ）
    spectate_active = BooleanProperty(False)
    spectate_auto = BooleanProperty(True)
    spectate_text = StringProperty("")
    # 観戦中に右パネルを畳んで盤を広げる（帯のボタン）。畳んでいる間は勝率・目差を帯の文言に添える
    spectate_panel_hidden = BooleanProperty(False)
    spectate_eval = StringProperty("")
    controls = ObjectProperty(None)
    global_hotkeys = ObjectProperty({})  # 登録できたグローバルホットキー {(ハンドラ名, 引数): "ctrl+alt+d"}（画面のキー一覧が使う）

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.engine = None
        self.contributing = False

        self.new_game_popup = None
        self.fileselect_popup = None
        self.config_popup = None
        self.ai_settings_popup = None
        self.teacher_settings_popup = None
        self.timer_settings_popup = None
        self.spectate_info_popup = None
        self.contribute_popup = None

        self.pondering = False
        self.show_move_num = bool(self.config("trainer/show_move_numbers", False))

        self.animate_contributing = False
        self.message_queue = Queue()

        self.last_key_down = None
        self.last_key_down_modifiers = []
        self.last_focus_event = 0
        self._tsumego_flash_event = None  # バナー一時メッセージの消去タイマー
        self._autoloop = None  # 詰碁自動ループのコントローラ（ctrl+alt+a で開始/停止）
        self._autoloop_lock = threading.Lock()  # ホットキーの二重起動を排他（起動処理は数秒かかる）
        self._autoloop_instances = []  # 起動したコントローラ全部（孤児が出ても停止で取りこぼさない）
        self._first_move_warmer = FirstMoveWarmer(self)
        self._spectate_session = None  # 観戦モードのセッション（dict）。None＝観戦していない
        self._spectate_importing = False  # 観戦自身の取り込み中（_do_new_game の「観戦を終える」フックを外す）
        self.overlay_load_mode()

    def log(self, message, level=OUTPUT_INFO):
        super().log(message, level)
        if level == OUTPUT_KATAGO_STDERR and "ERROR" not in self.controls.status.text:
            if self.contributing:
                self.controls.set_status(message, STATUS_INFO)
            elif "starting" in message.lower():
                self.controls.set_status("KataGo engine starting...", STATUS_INFO)
            elif message.startswith("Tuning"):
                self.controls.set_status(
                    "KataGo is tuning settings for first startup, please wait." + message, STATUS_INFO
                )
                return
            elif "ready" in message.lower():
                self.controls.set_status("KataGo engine ready.", STATUS_INFO)
        if (
            level == OUTPUT_ERROR
            or (level == OUTPUT_KATAGO_STDERR and "error" in message.lower() and "tuning" not in message.lower())
        ) and getattr(self, "controls", None):
            self.controls.set_status(f"ERROR: {message}", STATUS_ERROR)

    def handle_animations(self, *_args):
        if self.contributing and self.animate_contributing:
            self.engine.advance_showing_game()
        if (self.contributing and self.animate_contributing) or self.pondering:
            self.board_controls.engine_status_pondering += 5
        else:
            self.board_controls.engine_status_pondering = -1

    @property
    def play_analyze_mode(self):
        return self.play_mode.mode

    def toggle_continuous_analysis(self, quiet=False):
        if self.contributing:
            self.animate_contributing = not self.animate_contributing
        else:
            if self.pondering:
                self.controls.set_status("", STATUS_INFO)
            elif not quiet:  # See #549
                Clock.schedule_once(self.analysis_controls.hints.activate, 0)
            self.pondering = not self.pondering
            self.update_state()

    def toggle_move_num(self):
        self.show_move_num = not self.show_move_num
        self.update_state()

    def start(self):
        if self.engine:
            return
        self.board_gui.trainer_config = self.config("trainer")
        self.engine = KataGoEngine(self, self.config("engine"))
        threading.Thread(target=self._message_loop_thread, daemon=True).start()
        sgf_args = [
            f
            for f in sys.argv[1:]
            if os.path.isfile(f) and any(f.lower().endswith(ext) for ext in ["sgf", "ngf", "gib"])
        ]
        if sgf_args:
            self.load_sgf_file(sgf_args[0], fast=True, rewind=True)
        else:
            self._do_new_game(_log=False)

        Clock.schedule_interval(self.handle_animations, 0.1)
        Window.request_keyboard(None, self, "").bind(on_key_down=self._on_keyboard_down, on_key_up=self._on_keyboard_up)

        def set_focus_event(*args):
            self.last_focus_event = time.time()

        MDApp.get_running_app().root_window.bind(focus=set_focus_event)
        self._setup_global_hotkeys()

    def update_gui(self, cn, redraw_board=False):
        # Handle prisoners and next player display
        prisoners = self.game.prisoner_count
        top, bot = [w.__self__ for w in self.board_controls.circles]  # no weakref
        if self.next_player_info.player == "W":
            top, bot = bot, top
            self.controls.players["W"].active = True
            self.controls.players["B"].active = False
        else:
            self.controls.players["W"].active = False
            self.controls.players["B"].active = True
        self.board_controls.mid_circles_container.clear_widgets()
        self.board_controls.mid_circles_container.add_widget(bot)
        self.board_controls.mid_circles_container.add_widget(top)

        self.controls.players["W"].captures = prisoners["W"]
        self.controls.players["B"].captures = prisoners["B"]
        if self.spectate_active:  # 右パネルを畳んでいても形勢が読めるように（帯が表示する）
            self.spectate_eval = "  ".join(t for t in (cn.format_winrate(), cn.format_score()) if t)

        # update engine status dot
        if not self.engine or not self.engine.check_alive():
            self.board_controls.engine_status_col = Theme.ENGINE_DOWN_COLOR
        elif self.engine.is_idle():
            self.board_controls.engine_status_col = Theme.ENGINE_READY_COLOR
        else:
            self.board_controls.engine_status_col = Theme.ENGINE_BUSY_COLOR
        self.board_controls.queries_remaining = self.engine.queries_remaining()

        # 回答帳バナー（解析クエリ無しの純判定。回答帳に無い問題では "" ＝バナー非表示）
        self.tsumego_book_status = compute_tsumego_book_status(self.game)

        # redraw board/stones（小窓の「グラフ＋レポート」では盤が画面に無いので描かない。盤へ戻るときに描き直す）
        if self.compact_view == "report":
            self.compact_panel.update(cn)
        else:
            if redraw_board:
                self.board_gui.draw_board()
            self.board_gui.redraw_board_contents_trigger()
        self.controls.update_evaluation()
        self.controls.update_timer(1)
        # update move tree
        self.controls.move_tree.current_node = self.game.current_node

    def update_state(self, redraw_board=False):  # redirect to message queue thread
        self("update_state", redraw_board=redraw_board)

    def _do_update_state(
        self, redraw_board=False
    ):  # is called after every message and on receiving analyses and config changes
        # AI and Trainer/auto-undo handlers
        if not self.game or not self.game.current_node:
            return
        self.overlay_mark_dirty()  # 解析が届いた・設定が変わった＝アプリの盤への重ね描きを次の周で更新する
        cn = self.game.current_node
        if not self.contributing:
            last_player, next_player = self.players_info[cn.player], self.players_info[cn.next_player]
            if self.play_analyze_mode == MODE_PLAY and self.nav_drawer.state != "open" and self.popup_open is None:
                points_lost = cn.points_lost
                if (
                    last_player.human
                    and cn.analysis_complete
                    and points_lost is not None
                    and points_lost > self.config("trainer/eval_thresholds")[-4]
                ):
                    self.play_mistake_sound(cn)
                teaching_undo = cn.player and last_player.being_taught and cn.parent
                if (
                    teaching_undo
                    and cn.analysis_complete
                    and cn.parent.analysis_complete
                    and not cn.children
                    and not self.game.end_result
                ):
                    self.game.analyze_undo(cn)  # not via message loop
                if (
                    cn.analysis_complete
                    and next_player.ai
                    and not cn.children
                    and not self.game.end_result
                    and not (teaching_undo and cn.auto_undo is None)
                ):  # cn mismatch stops this if undo fired. avoid message loop here or fires repeatedly.
                    region = self.game.region_of_interest
                    if not region or cn.analysis.get("region_completed"):
                        self._do_ai_move(cn)
                        Clock.schedule_once(self._play_stone_sound, 0.25)
                    elif not cn.analysis.get("region_requested"):
                        # リージョン設定時、全盤fast解析だけでAIを発火させると刈り取り前の枠外・浅読み
                        # 候補を打ってしまう。リージョン解析が未発行の局面（手動リージョン選択直後等）
                        # では一度だけ発行して完了を待つ（Game.play/_do_tsumego_frame 経由は発行済み）
                        cn.analyze(self.game.engines[cn.next_player], region_of_interest=region)
            if self.engine:
                if self.pondering:
                    self.game.analyze_extra("ponder")
                else:
                    self.engine.stop_pondering()
        Clock.schedule_once(lambda _dt: self.update_gui(cn, redraw_board=redraw_board), -1)  # trigger?

    def update_player(self, bw, **kwargs):
        super().update_player(bw, **kwargs)
        if self.game:
            sgf_name = self.game.root.get_property("P" + bw)
            self.players_info[bw].name = None if not sgf_name or SGF_INTERNAL_COMMENTS_MARKER in sgf_name else sgf_name
            self._sync_engine_board_len()
        if self.controls:
            self.controls.update_players()
            self.update_state()
            self.compact_sync_players()
        for player_setup_block in PlayerSetupBlock.INSTANCES:
            player_setup_block.update_player_info(bw, self.players_info[bw])

    def _sync_engine_board_len(self):
        """AI の戦略に合わせて KataGo の NN バッファの大きさを切り替える（9路・13路専用の戦略だけ小さくする＝同じ読みが速い）"""
        prefer = getattr(self.engine, "prefer_board_len", None)  # 貢献モードのエンジンには無い
        if prefer is None or not self.game:
            return
        nodes = self.game.current_node.nodes_from_root
        # 開始待ちの間に開いている碁はもう終わったもの＝次の対局の盤に合わせる。大きい盤のままだと、対局の開始と
        # 同時に切り替えが始まって初手の読みと GPU を取り合う（実測 2026-12-24: 9路の初手 1.8 → 4.4 秒）
        # （盤が出て取り込むまでは同じ扱い。先に「待っていない」とすると、19路用の起動が一瞬はさまる）
        watcher = getattr(self, "_board_watcher", None) if getattr(self, "_board_watch_kind", None) == "waiting" else None
        waiting = watcher is not None and watcher.waiting
        old_game = watcher is not None and watcher.old_game is self.game
        in_use = not old_game and any(n.placements or (n.move and self.players_info[n.player].human) for n in nodes)
        ai_subtypes = [info.player_subtype for info in self.players_info.values() if info.ai]
        if not ai_subtypes and self.compact_view and not (self._spectate_session or self._spectate_importing):
            ai_subtypes = [self.compact_panel.strategy.selected[1]]  # 小窓で選んである戦略（監視を始めたときに AI になる）
        prefer(engine_board_len(ai_subtypes, self.game.board_size, in_use))
        # 盤を待つ間に、空の盤の黒番の初手を読んでおく（結果は捨てる。spec 同 §12）。小窓で監視を押す前も同じ
        idle = bool(self.compact_view) and getattr(self, "_board_watcher", None) is None and not in_use
        spectating = self._spectate_session or self._spectate_importing
        ready = (waiting or idle) and not spectating and len(set(ai_subtypes)) == 1
        self._first_move_warmer.request(
            ai_subtypes[0] if ready else None, self.config("game/rules", "japanese"), self.config("game/komi", 6.5)
        )

    def set_note(self, note):
        self.game.current_node.note = note

    # The message loop is here to make sure moves happen in the right order, and slow operations don't hang the GUI
    def _message_loop_thread(self):
        while True:
            game, msg, args, kwargs = self.message_queue.get()
            try:
                self.log(f"Message Loop Received {msg}: {args} for Game {game}", OUTPUT_EXTRA_DEBUG)
                if game != self.game.game_id:
                    self.log(
                        f"Message skipped as it is outdated (current game is {self.game.game_id}", OUTPUT_EXTRA_DEBUG
                    )
                    continue
                msg = msg.replace("-", "_")
                if self.contributing:
                    if msg not in [
                        "katago_contribute",
                        "redo",
                        "undo",
                        "update_state",
                        "save_game",
                        "find_mistake",
                    ]:
                        self.controls.set_status(
                            i18n._("gui-locked").format(action=msg), STATUS_INFO, check_level=False
                        )
                        continue
                fn = getattr(self, f"_do_{msg}")
                fn(*args, **kwargs)
                if msg != "update_state":
                    self._do_update_state()
            except Exception as exc:
                self.log(f"Exception in processing message {msg} {args}: {exc}", OUTPUT_ERROR)
                traceback.print_exc()

    def __call__(self, message, *args, **kwargs):
        if self.game:
            if message.endswith("popup"):  # gui code needs to run in main kivy thread.
                if self.contributing and "save" not in message and message != "contribute-popup":
                    self.controls.set_status(
                        i18n._("gui-locked").format(action=message), STATUS_INFO, check_level=False
                    )
                    return
                fn = getattr(self, f"_do_{message.replace('-', '_')}")
                if self.compact_view:  # 小窓の大きさでは操作できないので、全体表示に戻してから開く
                    Clock.schedule_once(lambda _dt: self.compact_run_in_full(lambda: fn(*args, **kwargs)), -1)
                    return
                Clock.schedule_once(lambda _dt: fn(*args, **kwargs), -1)
            else:  # game related actions
                self.message_queue.put([self.game.game_id, message, args, kwargs])

    def _do_new_game(self, move_tree=None, analyze_fast=False, sgf_filename=None, _log=True):
        if getattr(self, "_spectate_session", None) is not None and not getattr(self, "_spectate_importing", False):
            # 観戦中に新規対局・棋譜の読み込み・詰碁の出題などでゲームが作り直された＝観戦を終える（spectate spec §5.3）。
            # 観戦自身の取り込み（開始・取り込み直し）は除く。対局者設定はここで観戦の開始前に戻る
            self._spectate_end()
        # 詰碁の白番自動反映は局面に紐づくので、新しい局面になったら止める。次のキャプチャが
        # 張り直す。対局監視モード（kind="game"）は巻き添えにしない
        if self._stop_board_watcher(kinds=("tsumego",)):
            self.log("tsumego_watch: 新しい局面になったため白番の自動反映を停止しました", OUTPUT_INFO)
            self._board_watch_status("", "")
        if _log:
            self.start_game_log()
        self.pondering = False
        mode = self.play_analyze_mode
        if (move_tree is not None and mode == MODE_PLAY) or (move_tree is None and mode == MODE_ANALYZE):
            self.play_mode.switch_ui_mode()  # for new game, go to play, for loaded, analyze
        self.board_gui.animating_pv = None
        self.board_gui.reset_rotation()
        if self.tsumego_recording and getattr(self, "_tsumego_record_prev_black", None):
            # 記録モードのまま新規対局＝記録の放棄。黒プレイヤーを記録前の状態に戻す
            prev = self._tsumego_record_prev_black
            self._tsumego_record_prev_black = None
            self.update_player("B", player_type=prev[0], player_subtype=prev[1])
        self.engine.on_new_game()  # clear queries
        self.game = Game(
            self,
            self.engine,
            move_tree=move_tree,
            analyze_fast=analyze_fast or not move_tree,
            sgf_filename=sgf_filename,
        )
        if getattr(self, "_board_watch_kind", None) == "game":
            # 対局監視は新規対局をまたいで生きる（上の _stop_board_watcher は詰碁用しか止めない）が、
            # Game を作り直すと board_watch_active / prefetch_replies は初期値に戻る。張り直さないと
            # 応手先読みと難解のヨセ即応（enigma spec 追記7）が2局目から黙って死ぬ（実測 2026-08-27）
            apply_game_watch_flags(self.game, self._config.get("board_watch"))

        def _reset_book_props(_dt):
            self.tsumego_book_ready = False
            self.tsumego_recording = False
            self.tsumego_book_status = ""  # 新しい盤ではバナーを一旦消す（照合後に update_gui が立て直す）
            if self._tsumego_flash_event is not None:  # 前の盤の一時メッセージを持ち越さない
                self._tsumego_flash_event.cancel()
                self._tsumego_flash_event = None
            self.tsumego_banner_flash = ""

        Clock.schedule_once(_reset_book_props, 0)
        for bw, player_info in self.players_info.items():
            player_info.sgf_rank = self.game.root.get_property(bw + "R")
            player_info.calculated_rank = None
            if sgf_filename is not None:  # load game->no ai player
                player_info.player_type = PLAYER_HUMAN
                player_info.player_subtype = PLAYING_NORMAL
            self.update_player(bw, player_type=player_info.player_type, player_subtype=player_info.player_subtype)
        self.controls.graph.initialize_from_game(self.game.root)
        self.update_state(redraw_board=True)

    def _do_katago_contribute(self):
        # 観戦中なら先に終える（対局を差し替えるうえ、貢献モード中は spectate-stop がメッセージの許可一覧で止められる）。
        # 観戦していなければ何もしない
        self._spectate_end()
        if self.contributing and not self.engine.server_error and self.engine.katago_process is not None:
            return
        self.contributing = self.animate_contributing = True  # special mode
        if self.play_analyze_mode == MODE_PLAY:  # switch to analysis view
            self.play_mode.switch_ui_mode()
        self.pondering = False
        self.board_gui.animating_pv = None
        for bw, player_info in self.players_info.items():
            self.update_player(bw, player_type=PLAYER_AI, player_subtype=AI_DEFAULT)
        self.engine.shutdown(finish=False)
        self.engine = KataGoContributeEngine(self)
        self.game = BaseGame(self)

    def _do_insert_mode(self, mode="toggle"):
        self.game.set_insert_mode(mode)
        if self.play_analyze_mode != MODE_ANALYZE:
            self.play_mode.switch_ui_mode()

    def _do_ai_move(self, node=None):
        if node is None or self.game.current_node == node:
            mode = self.next_player_info.strategy
            settings = self.config(f"ai/{mode}")
            if settings is not None:
                move, _played = generate_ai_move(self.game, mode, settings)
                if _played is None:  # 解析が捨てられた／局面が動いた＝着手していない（上流 v1.20.0）
                    return
                # 自動ループ（詰碁）: 黒＝AI の着手をアプリ盤へタップするのはループ側の仕事。
                # ここが「KaTrain が正解手を決めた」瞬間そのものなので、その座標を渡す
                # （パスは Move.coords が None＝コントローラ側が無視する）
                autoloop = getattr(self, "_autoloop", None)
                if autoloop is not None and move is not None and move.player == "B":
                    autoloop.on_black_move(id(self.game), move.coords)
                # 対局監視モード: AI の手はユーザーが手でアプリへタップするので、その交点をアプリ盤の上に
                # 強調表示する（監視スレッドの ahead 判定を待たず着手と同時に出す。消すのは監視側＝
                # アプリ盤に石が現れて in_sync になった周。board_watch spec 追記6）
                if getattr(self, "_board_watch_kind", None) == "game" and move is not None and move.coords is not None:
                    from katrain.core.board_watch import move_to_grid

                    self._board_watch_ahead(move_to_grid(move.coords, self.game.board_size[0]))
            else:
                self.log(f"AI Mode {mode} not found!", OUTPUT_ERROR)

    def _do_undo(self, n_times=1):
        if n_times == "smart":
            n_times = 1
            if self.play_analyze_mode == MODE_PLAY and self.last_player_info.ai and self.next_player_info.human:
                n_times = 2
        self.board_gui.animating_pv = None
        self.game.undo(n_times)

    def _do_reset_analysis(self):
        self.game.reset_current_analysis()

    def _do_resign(self):
        self.game.current_node.end_state = f"{self.game.current_node.player}+R"

    def _tsumego_message(self, message, kind="save", seconds=5.0):
        """記録ボタンの操作結果を盤上バナーに一時表示する（回答帳スペック追記2）。

        詰碁ビューでは右パネルごとステータス欄が消えるので `set_status` は画面に出ない。
        通常表示のためにステータス欄にも従来どおり出しつつ、バナーにも重ねて出す。
        メッセージループスレッドから呼ばれるため、プロパティ更新は Clock 経由で行う。
        """
        self.controls.set_status(message, STATUS_INFO)

        def _clear(_dt):
            self._tsumego_flash_event = None
            self.tsumego_banner_flash = ""

        def _show(_dt):
            if self._tsumego_flash_event is not None:  # 連打時は前のタイマーを捨てて出し直す
                self._tsumego_flash_event.cancel()
            self.tsumego_banner_flash_kind = kind
            self.tsumego_banner_flash = message
            self._tsumego_flash_event = Clock.schedule_once(_clear, seconds)

        Clock.schedule_once(_show, 0)

    def _do_tsumego_record_toggle(self):
        """回答帳: 「正解手順を記録」/「この手順を保存」ボタン（回答帳スペック§6）。"""
        from katrain.core.tsumego_solver_api import moves_from_game

        game = self.game
        key = getattr(game, "tsumego_book_key", None)
        if not key:
            self._tsumego_message("詰碁キャプチャの出題中のみ記録できます", kind="warn")
            return
        if not self.tsumego_recording:
            # 記録モード開始: root に巻き戻し、黒を人間にして黒白両方を手入力できるようにする
            if getattr(self, "_tsumego_record_prev_black", None) is None:
                self._tsumego_record_prev_black = (
                    self.players_info["B"].player_type,
                    self.players_info["B"].player_subtype,
                )
            self.board_gui.animating_pv = None
            game.undo(9999)
            self.update_player("B", player_type=PLAYER_HUMAN, player_subtype=PLAYING_NORMAL)
            Clock.schedule_once(lambda _dt: setattr(self, "tsumego_recording", True), 0)
            self._tsumego_message(
                "記録モード: アプリの正解どおりに黒白両方を打ち、終わったら「この手順を保存」",
                kind="info",
                seconds=8,
            )
            return
        # 保存
        moves = moves_from_game(game)
        Clock.schedule_once(lambda _dt: setattr(self, "tsumego_recording", False), 0)
        prev = getattr(self, "_tsumego_record_prev_black", None)
        self._tsumego_record_prev_black = None
        if prev:
            self.update_player("B", player_type=prev[0], player_subtype=prev[1])
        if not moves or moves[0][1] != "B":
            self._tsumego_message("手順が空か黒番から始まっていないため記録を破棄しました", kind="warn")
            return
        added, n = self._save_answer_line(game.tsumego_app_grid, moves)
        if added:
            self._tsumego_message(f"正解手順を回答帳に保存しました（{n}手）", kind="save")
        else:
            self._tsumego_message("同じ手順が記録済みです（回答帳は変更なし）", kind="info")

    def _save_answer_line(self, base_grid, moves, protect_log=True):
        """回答帳へ 1 手順を保存する（記録ボタンと自動ループの共用）。

        base_grid は枠を張る前の認識グリッド（= game.tsumego_app_grid = アプリの盤）。moves は
        KaTrain 座標 (x, y) の (coords, color) 列（パスは None）。キーは `_do_tsumego_capture_apply` と
        同じ canonicalize なので、同じ盤なら同じ entry に追記される。戻り値 (追加されたか, 手数)。

        自動ループ（`_autoloop_callbacks`）からはメッセージループ外のワーカースレッドで呼ばれるが、
        ここで触るのは回答帳ファイル・ログ・`game.tsumego_book_entry` だけで Kivy のプロパティは
        更新しない（＝Clock を経由する必要がない）。

        protect_log=False は「いま開いているログはこの手順の問題のものではない」ときに渡す
        （自動ループの CAPTURE_FAILED 経由の収穫＝キャプチャできていないので、開いているのは
        **前の問題**のログ。保護すると無関係なログが自動削除されずに残り続ける）。
        """
        from katrain.core import tsumego_answer_book as answer_book
        from katrain.core.tsumego_problem import grid_to_stones

        bk_black, bk_white, (bk_size, _) = grid_to_stones(base_grid)
        key, transforms = answer_book.canonicalize(bk_black, bk_white, bk_size, "B")
        t0 = transforms[0]
        line = answer_book.moves_to_canonical(moves, t0, bk_size)
        canonical_black = sorted(
            answer_book.point_to_gtp(answer_book.transform_point(p, t0, bk_size)) for p in bk_black
        )
        canonical_white = sorted(
            answer_book.point_to_gtp(answer_book.transform_point(p, t0, bk_size)) for p in bk_white
        )
        book = answer_book.get_book(lambda msg: self.log(msg, OUTPUT_INFO))
        added = book.add_line(key, bk_size, "B", canonical_black, canonical_white, line)
        game = self.game
        if getattr(game, "tsumego_book_key", None) == key:
            game.tsumego_book_entry = book.lookup(key)  # 保存直後から再生可能（root に戻して検証できる）
        # 回答帳に入った問題のログは自動削除の対象から外す（誤答した問題も、解析が長かったので
        # 次から即答させたい正解済みの問題も同じく残す）。認識盤面・キャプチャ設定
        # （komi/ko/margin/black_to_attack/枠なし）と各手の判定が揃っているこのファイルが、
        # 後から回答帳なしで出題し直して正解／誤答を比べるときの入力になる
        kept = None
        if protect_log:
            kept = self.keep_current_log(key=key, note=f"answer_book {len(line)}手 {' '.join(line)}")
        if kept:
            self.log(f"tsumego_answer_book: このログを保護しました（自動削除しません）: {kept}", OUTPUT_INFO)
        return added, len(line)

    def _record_correct_answer(self, token):
        """自動ループ: 正解した問題の実際の手順を回答帳へ自動保存する。

        目的は再出題の解析なし0秒即答（時間・解析コストの節約）と、拮抗局面で run ごとに
        揺れる正解の凍結（一度アプリが受理した手順は以後100%になる）。回答帳の記録どおりに
        解答した問題（should_record_line が False）は再記録しない。白が記録から逸脱して
        通常パイプラインで正解した手順は新しい line として同じ entry に追記される。

        ワーカースレッドから呼ばれる（_save_answer_line と同じ扱い）。token は出題時の
        id(game) で、局面が既に別の問題に変わっていたら何もしない。
        戻り値 (状態, 手数): 状態は "saved" / "duplicate" / "book" / "skipped:<理由>"。
        """
        from katrain.core import tsumego_answer_book as answer_book
        from katrain.core.tsumego_solver_api import moves_from_game

        game = self.game
        if id(game) != token:
            return "skipped:game_changed", 0
        base = getattr(game, "tsumego_app_grid", None)
        if not getattr(game, "tsumego_book_key", None) or not base:
            return "skipped:no_capture", 0
        moves = moves_from_game(game)
        if not moves or moves[0][1] != "B":
            return "skipped:bad_moves", 0
        entry = getattr(game, "tsumego_book_entry", None)
        transforms = getattr(game, "tsumego_book_transforms", None)
        if not answer_book.should_record_line(entry, transforms, moves, len(base)):
            return "book", 0
        added, n = self._save_answer_line(base, moves)
        return ("saved" if added else "duplicate"), n

    def _do_redo(self, n_times=1):
        self.board_gui.animating_pv = None
        self.game.redo(n_times)

    def _do_rotate(self):
        self.board_gui.rotate_gridpos()

    def _do_find_mistake(self, fn="redo"):
        self.board_gui.animating_pv = None
        getattr(self.game, fn)(9999, stop_on_mistake=self.config("trainer/eval_thresholds")[-4])

    def _do_switch_branch(self, *args):
        self.board_gui.animating_pv = None
        self.controls.move_tree.switch_branch(*args)

    def _play_stone_sound(self, _dt=None):
        play_sound(random.choice(Theme.STONE_SOUNDS))

    def _do_play(self, coords):
        self.board_gui.animating_pv = None
        try:
            old_prisoner_count = self.game.prisoner_count["W"] + self.game.prisoner_count["B"]
            self.game.play(Move(coords, player=self.next_player_info.player))
            if old_prisoner_count < self.game.prisoner_count["W"] + self.game.prisoner_count["B"]:
                play_sound(Theme.CAPTURING_SOUND)
            elif not self.game.current_node.is_pass:
                self._play_stone_sound()

        except IllegalMoveException as e:
            self.controls.set_status(f"Illegal Move: {str(e)}", STATUS_ERROR)

    def _do_board_watch_play(self, coords, color, expect_move_number):
        """盤面監視が検出した相手の着手を反映する。

        "play" を流用しないのは、_do_play が色を引数に取らず「その時点の」
        next_player_info.player で打つため。ワーカーが検査した手番はキュー投入前の
        スナップショットで、投入から実行までの間にホイール undo/redo（on_touch_up、
        :1940-1943）やキーボード undo（:2037）が1手ぶん parity を反転させると、空点への
        合法手として**例外もログも無しに逆色の石が入る**。ここで再検証して不一致なら捨てる。
        """
        node = self.game.current_node
        if node.depth != expect_move_number or node.next_player != color:
            self.log(
                f"board_watch: 注入を破棄しました（手数 {node.depth}!={expect_move_number} / "
                f"手番 {node.next_player}!={color}）",
                OUTPUT_INFO,
            )
            self._board_watch_status(BW_STATUS_WARN, "着手の直前に局面が変わったため注入を取り消しました")
            return
        self.board_gui.animating_pv = None
        try:
            old_prisoner_count = self.game.prisoner_count["W"] + self.game.prisoner_count["B"]
            self.game.play(Move(coords, player=color))
            if old_prisoner_count < self.game.prisoner_count["W"] + self.game.prisoner_count["B"]:
                play_sound(Theme.CAPTURING_SOUND)
            else:
                self._play_stone_sound()
            self.log(f"board_watch: 相手の着手 {Move(coords, player=color).gtp()} を反映しました", OUTPUT_INFO)
        except IllegalMoveException as e:
            self.log(f"board_watch: 注入した手が非合法でした: {e}", OUTPUT_INFO)
            self._board_watch_status(BW_STATUS_WARN, f"注入した手が非合法でした: {e}")

    def _do_board_watch_swap(self, coords, color, expect_move_number, replaced_coords):
        """盤面監視: アプリで決定手の代わりに表示中の別の候補が打たれた＝KaTrain の最終手をその手に差し替える。

        （board-watch spec 追記15）。監視スレッドの判定はキュー投入前のスナップショットなので、ここで
        「最終手が監視の見た手のまま・その色・手数・まだ先が無い」を確かめ直し、違えば捨てる
        （`_do_board_watch_play` と同じ作法）。差し替えた手のノードには、元の決定手と残りの候補を
        「差し替え可能な手」として引き継ぐ＝アプリの仮置きや読み違いで差し替えても、同じ規則で戻せる。
        """
        from katrain.core.move_candidates import swap_targets

        node = self.game.current_node
        last = node.move
        if (
            node.depth != expect_move_number
            or last is None
            or last.player != color
            or last.coords is None
            or tuple(last.coords) != tuple(replaced_coords)
            or node.children
        ):
            self.log(
                f"board_watch: 差し替えを破棄しました（手数 {node.depth}!={expect_move_number} か、最終手が変わった）",
                OUTPUT_INFO,
            )
            return
        new_move = Move(coords, player=color)
        carried = (swap_targets(node) | {last.gtp()}) - {new_move.gtp()}
        self.board_gui.animating_pv = None
        try:
            new_node = self.game.replace_last_move(new_move)
        except IllegalMoveException as e:
            self.log(f"board_watch: 差し替え先 {new_move.gtp()} が非合法でした: {e}", OUTPUT_INFO)
            self._board_watch_status(BW_STATUS_WARN, f"アプリで打たれた手に差し替えられません: {e}")
            return
        new_node.watch_swap_carry = frozenset(carried)
        new_node.ai_decision = {"kind": "swap", "from": last.gtp(), "trap": False}
        new_node.ai_thoughts = (
            f"board_watch: replaced the AI move {last.gtp()} with {new_move.gtp()} (played in the app)."
        )
        self._play_stone_sound()
        self.log(
            f"board_watch: アプリで打たれた {new_move.gtp()} に差し替えました（KaTrain の決定手は {last.gtp()}）",
            OUTPUT_INFO,
        )

    def _board_watch_reject_tsumego(self, ai_players):
        """AI 側が詰碁専用戦略なら、対局の監視を断って True を返す"""
        ai_subtype = self.players_info[ai_players[0]].player_subtype
        if ai_subtype not in (AI_TSUMEGO, AI_TSUMEGO_SOLVER):
            return False
        # 直前が詰碁キャプチャだと ROI に加えて B=ai:tsumego(_solver) も残る
        # （_do_capture_fullboard_apply が両方を人間に戻しているのと同じ事故、design §3.2）。
        # どの戦略に差し替えるかはユーザーの選択なので勝手に選ばず拒否するだけにする。
        # ただし詰碁専用戦略は tsumego_view=True で対局者パネルごと隠れているため、拒否だけ
        # だと設定を変える手段が見えない。パネルを復元してから拒否する
        self.tsumego_view = False
        self.log(
            f"board_watch: {ai_players[0]} が詰碁専用戦略（{ai_subtype}）のため開始しません",
            OUTPUT_INFO,
        )
        self._board_watch_status(
            BW_STATUS_WARN,
            "AI 側が詰碁専用の戦略のままです。対局用の戦略に変更してから開始してください",
        )
        return True

    def _do_board_watch_wait(self, make_reader, reason):
        """監視を始めたいが盤がまだ読めない。盤が出るまで待つ（BoardStartWaiter・spec 追記19）。

        待っても始められない設定（AI が1人でない・詰碁専用戦略）は、対局が始まってからでは遅いので先に断る。
        小窓では開始時に compact_prepare_watch が AI を入れるので人数は見ない（ここで入れると、
        今開いている棋譜の続きを AI が打ち始める）
        """
        from katrain.core.board_watch import BoardStartWaiter, watch_player_assignment, watch_settings_from_config

        if getattr(self, "_board_watcher", None) is not None:
            return
        ai_players = [bw for bw, info in self.players_info.items() if info.ai]
        color, problem = watch_player_assignment(ai_players, None)
        if color is None and not self.compact_view:
            self._board_watch_status(BW_STATUS_WARN, problem)
            return
        if color is not None and self._board_watch_reject_tsumego(ai_players):
            return
        watch_cfg = self._config.get("board_watch") or {}
        waiter = BoardStartWaiter(
            make_reader=make_reader,
            on_ready=lambda *args: self("board-watch-ready", *args),
            on_status=self._board_watch_status,
            on_timeout=lambda w: Clock.schedule_once(lambda _dt: self._board_watch_idle_stopped(w), 0),
            timeout_sec=watch_settings_from_config(watch_cfg).auto_stop_sec,
            timeout_hint=f"（{watch_cfg.get('hotkey') or 'ctrl+alt+d'} で再開）",
        )
        waiter.old_game = self.game
        self._board_watcher = waiter
        self._board_watch_kind = "waiting"
        waiter.start()
        self._sync_engine_board_len()
        self.log(f"board_watch: 盤面をまだ認識できないため、対局の開始を待ちます: {reason}", OUTPUT_INFO)

    def _do_board_watch_ready(self, waiter, reader, grid, size, near_color):
        """待っていた盤が出た。監視を始める。取り消し・ほかの監視とすれ違った古い知らせなら何もしない"""
        if getattr(self, "_board_watcher", None) is not waiter:
            return
        waiter.stop()  # _board_watcher には開始が済むまで残す＝小窓の「画面に写さない」が途切れない
        self.log(f"board_watch: 盤面を認識しました（手前={near_color or '?'}）。監視を開始します", OUTPUT_INFO)
        try:
            self._do_board_watch_start(reader, grid, size, near_color=near_color)
        finally:
            if self._board_watcher is waiter:  # 開始を断られた（理由はバナーに出ている）
                self._stop_board_watcher()

    def _do_board_watch_start(self, reader, grid, size, near_color=None, force_import=False):
        """監視の開始。前提チェック → 必要なら局面取り込み → プレイモード → スレッド起動。

        既存の capture-fullboard-apply は流用しない（両者を人間に戻す・raise_window で
        フォーカスを奪う・解析モードに入る、の3つが監視モードに不都合）。
        new-game と後続を分けると game_id 更新で後続メッセージが黙って破棄されるため、
        ここで1メッセージ内に完結させる（_do_tsumego_capture_apply と同じ作法）。

        near_color は対局者アイコンから読んだ手前（自分）の色（spec 追記10）。読めていれば KaTrain の AI を
        その色へ移す（戦略は今 AI にしている側のもの）。None なら従来どおりプレイヤー設定のまま。
        force_import は「アプリで次の対局が始まった」経路（_do_board_watch_new_game）用で、盤が一致して
        いても取り込み直す＝前の対局の棋譜の続きに次の対局を積まない
        """
        from katrain.core.board_watch import (
            IDLE_STOP_TEXT,
            BoardWatcher,
            board_sgf,
            grid_to_move,
            import_next_player,
            stones_to_grid,
            strategy_board_len,
            strategy_size_warning,
            watch_player_assignment,
            watch_settings_from_config,
        )
        from katrain.core import screen_cursor
        from katrain.core.screen_marker import MarkerSet

        self.compact_prepare_watch()
        ai_players = [bw for bw, info in self.players_info.items() if info.ai]
        ai_color, assignment = watch_player_assignment(ai_players, near_color)
        if ai_color is None:
            self._board_watch_status(BW_STATUS_WARN, assignment)
            return
        ai_subtype = self.players_info[ai_players[0]].player_subtype
        if self._board_watch_reject_tsumego(ai_players):
            return
        human_color = "W" if ai_color == "B" else "B"
        if ai_color != ai_players[0]:
            # 対局者アイコンから読んだ手前の色へ AI を移す（spec 追記10）。戦略は今 AI にしている側のもの、
            # 人間側の設定（通常／指導）は入れ替え前に人間だった側のものをそのまま使う
            human_subtype = self.players_info[ai_color].player_subtype
            self.update_player(ai_color, player_type=PLAYER_AI, player_subtype=ai_subtype)
            self.update_player(human_color, player_type=PLAYER_HUMAN, player_subtype=human_subtype)
        self.log(
            f"board_watch: KaTrain の AI は{'黒' if ai_color == 'B' else '白'}（{ai_subtype}・{assignment}）",
            OUTPUT_INFO,
        )
        size_warning = strategy_size_warning(i18n._(ai_subtype), strategy_board_len(ai_subtype), size)
        if size_warning:
            # 路数専用の戦略を違う路数の盤で使うと KataGo の最善手しか打たない（実測 2026-12-17）。開始は止めない
            # （警告だけ）。バナーは _board_watch_game_status が「監視中」の代わりに出し続ける
            self.log(f"board_watch: {size_warning}", OUTPUT_INFO)
        if self.game.region_of_interest is not None:
            self.game.set_region_of_interest([0, 0, 0, 0])  # 解除（詰碁キャプチャの残骸）
        size_x, size_y = self.game.board_size
        current = stones_to_grid(((s.coords, s.player) for s in self.game.stones), size_x) if size_x == size_y else None
        importing = force_import or current != grid or size_x != size
        if not importing:
            self.compact_align_rules()  # 取り込まない＝開いている碁のコミのまま始まるので、小窓の値に合わせる
        if importing:
            # 取り込みの手番は純関数に決めさせる（判定ロジックは __main__ に置かない・spec §1）。
            # 盤上2子以内は取りが起き得ないので石数から確定でき、それ以外は取りでパリティが
            # 崩れる（b-w = cw-cb）ので安全側の human_color に倒す。根拠は reason で受け取り
            # そのままログへ出す（詳細は board_watch.import_next_player の docstring）
            komi = self.config("game/komi", 6.5)
            rules = self.config("game/rules", "japanese")
            # 対応する盤（囲碁クエスト・木目盤アプリ・野狐囲碁）はどれも直前手の印から最後に打った色が分かる（spec 追記14）。読めなければ None＝従来どおり
            last_mover = reader.last_mover_color() if hasattr(reader, "last_mover_color") else None
            next_player, reason = import_next_player(grid, human_color, last_mover)
            try:
                move_tree = KaTrainSGF.parse_sgf(board_sgf(grid, komi, rules, next_player))
            except ParseError as e:
                self.log(f"board_watch: 取り込み SGF の解析に失敗: {e}", OUTPUT_ERROR)
                self._board_watch_status(BW_STATUS_WARN, f"局面を取り込めません: {e}")
                return
            self._do_new_game(move_tree=move_tree)
            self.log(
                f"board_watch: アプリの局面（{size}路）を取り込みました（手番={next_player}・{reason}）",
                OUTPUT_INFO,
            )
            # move_tree ありの new-game は解析モードに入るので、プレイモードへ戻す。
            # switch_ui_mode のトグルは他所の予約済みクリックと競合して mode の読み値が狂う
            Clock.schedule_once(lambda _dt: self.play_mode.play.trigger_action(duration=0), 0)
        elif self.play_analyze_mode != MODE_PLAY:
            Clock.schedule_once(lambda _dt: self.play_mode.play.trigger_action(duration=0), 0)

        def on_move(i, j, color, move_number, board_size):
            self("board-watch-play", grid_to_move(i, j, board_size), color, move_number)

        def on_swap(i, j, color, move_number, board_size, replaced):
            # アプリで決定手の代わりに表示中の別の候補が打たれた（spec 追記15）
            self(
                "board-watch-swap",
                grid_to_move(i, j, board_size),
                color,
                move_number,
                grid_to_move(replaced[0], replaced[1], board_size),
            )

        watch_cfg = self._config.get("board_watch") or {}
        # AI の手をアプリ盤の上に強調表示する輪（screen_marker・spec 追記6）。座標は reader が持つ
        # 窓矩形＋盤矩形から引くので reader も持っておく。前回の輪が残っていれば捨てる
        self._board_watch_marker_close()
        self._board_watch_reader = reader
        if MarkerSet.available():
            # ON/OFF・色・候補の表示は _board_watch_ahead が毎回設定を読む＝設定画面で変えれば走っている監視にも効く。
            # 輪は決定手＋ほかの候補（最善手・第一感・人間らしい手）で最大4つ（spec 追記15）
            self._board_watch_marker = MarkerSet(log=lambda message: self.log(message, OUTPUT_INFO))
        if screen_cursor.available():
            # AI の着手の交点へマウスカーソルを運ぶ（screen_cursor・spec 追記8）。ON/OFF は
            # _board_watch_ahead が毎回設定を読む。前面判定は reader と同じ窓タイトルで行う
            self._board_watch_cursor = screen_cursor.CursorParker(
                window_title=reader.window_title, log=lambda message: self.log(message, OUTPUT_INFO)
            )
        hotkey = watch_cfg.get("hotkey") or "ctrl+alt+d"
        watcher = BoardWatcher(
            capture_fn=self.overlay_open(reader),  # 読んだ盤を重ね描きにも渡す（撮影は増えない）
            get_state_fn=self.overlay_game_state,
            on_move=on_move,
            on_status=self._board_watch_game_status,
            on_ahead=self._board_watch_ahead,
            on_swap=on_swap,
            settings=watch_settings_from_config(watch_cfg),
            # 対局が auto_stop_sec 進まなければ自分で止まる（アプリの投了・時間切れは KaTrain に
            # 伝わらない＝終局後の空回り対策・spec 追記9）。後始末は Kivy スレッドで行う
            on_idle_stop=lambda: Clock.schedule_once(lambda _dt: self._board_watch_idle_stopped(watcher), 0),
            idle_stop_text=IDLE_STOP_TEXT + f"（{hotkey} で再開）",
            # 連続対局（spec 追記10）: アプリで次の対局が始まったら、監視スレッドは自分で止まってここへ知らせる。
            # 張り直し（色の入れ替え＋取り込み）はメッセージループで行う（監視スレッドから stop() は呼べない）
            player_color_fn=reader.near_player_color,
            on_new_game=lambda new_grid, new_size, color: self(
                "board-watch-new-game", watcher, reader, new_grid, new_size, color
            ),
        )
        existing = getattr(self, "_board_watcher", None)
        if existing is not None:
            existing.stop()
            if getattr(self, "_board_watch_kind", None) != "waiting":  # 開始待ちからの引き継ぎは重複ではない
                self.log("board_watch: 開始が重複したため前の監視スレッドを停止しました", OUTPUT_INFO)
        self._board_watcher = watcher
        self._first_move_warmer.game_started()
        self._board_watch_kind = "game"  # _do_new_game の詰碁専用フックに巻き込まれないように
        # 相手の応手 top-K の子局面を先読みして NN キャッシュを温める（spec 追記4）。
        # 監視 OFF まで有効。0 で無効＝先読み導入前と同じ挙動
        prefetch = apply_game_watch_flags(self.game, self._config.get("board_watch"))
        watcher.start()
        self.log(f"board_watch: 監視を開始しました（応手先読み {prefetch} 手）", OUTPUT_INFO)

    def _do_board_watch_new_game(self, watcher, reader, grid, size, near_color):
        """監視中にアプリで次の対局が始まった（spec 追記10）。監視を張り直す＝色の入れ替え＋局面の取り込み。

        監視スレッドは on_new_game を呼んだ周で自分で止まっている。張り替え・手動停止とすれ違った古い
        監視なら何もしない（新しい監視を巻き添えにしない＝_board_watch_idle_stopped と同じ identity 判定）。
        止めてから開始するので、開始の前提チェックで拒否されても監視は残らない（バナーの警告だけが残る）
        """
        if getattr(self, "_board_watcher", None) is not watcher:
            return
        self._stop_board_watcher()
        self.log(f"board_watch: アプリで新しい対局（{size}路）が始まったため監視を張り直します", OUTPUT_INFO)
        self._do_board_watch_start(reader, grid, size, near_color=near_color, force_import=True)

    def _do_analyze_extra(self, mode, **kwargs):
        self.game.analyze_extra(mode, **kwargs)

    def _do_selfplay_setup(self, until_move, target_b_advantage=None):
        self.game.selfplay(int(until_move) if isinstance(until_move, float) else until_move, target_b_advantage)

    def _do_select_box(self):
        self.controls.set_status(i18n._("analysis:region:start"), STATUS_INFO)
        self.board_gui.selecting_region_of_interest = True

    def _do_new_game_popup(self):
        self.controls.timer.paused = True
        if not self.new_game_popup:
            self.new_game_popup = I18NPopup(
                title_key="New Game title", size=[dp(800), dp(900)], content=NewGamePopup(self)
            ).__self__
            self.new_game_popup.content.popup = self.new_game_popup
        self.new_game_popup.open()
        self.new_game_popup.content.update_from_current_game()

    def _do_timer_popup(self):
        self.controls.timer.paused = True
        if not self.timer_settings_popup:
            self.timer_settings_popup = I18NPopup(
                title_key="timer settings", size=[dp(600), dp(500)], content=ConfigTimerPopup(self)
            ).__self__
            self.timer_settings_popup.content.popup = self.timer_settings_popup
        self.timer_settings_popup.open()

    def _do_spectate_info_popup(self):
        """観戦の対局情報の入力欄を開く（Kivy スレッド）。ポップアップは初回だけ作り、開くたびに現在値を入れ直す"""
        session = getattr(self, "_spectate_session", None)
        if session is None:
            return
        if not self.spectate_info_popup:
            self.spectate_info_popup = I18NPopup(
                title_key="spectate:info-title", size=[dp(600), dp(560)], content=SpectateInfoPopup(self)
            ).__self__
            self.spectate_info_popup.content.popup = self.spectate_info_popup
        tip = session.get("tip")
        has_moves = tip is not None and tip is not tip.root
        self.spectate_info_popup.content.load_values(self.spectate_info_values(), has_moves)
        self.spectate_info_popup.open()

    def _do_teacher_popup(self):
        self.controls.timer.paused = True
        if not self.teacher_settings_popup:
            self.teacher_settings_popup = I18NPopup(
                title_key="teacher settings", size=[dp(800), dp(825)], content=ConfigTeacherPopup(self)
            ).__self__
            self.teacher_settings_popup.content.popup = self.teacher_settings_popup
        self.teacher_settings_popup.open()

    def _do_config_popup(self):
        self.controls.timer.paused = True
        if not self.config_popup:
            self.config_popup = I18NPopup(
                title_key="general settings title", size=[dp(1200), dp(950)], content=ConfigPopup(self)
            ).__self__
            self.config_popup.content.popup = self.config_popup
            self.config_popup.title += ": " + self.config_file
        self.config_popup.open()

    def _do_contribute_popup(self):
        if not self.contribute_popup:
            self.contribute_popup = I18NPopup(
                title_key="contribute settings title", size=[dp(1100), dp(800)], content=ContributePopup(self)
            ).__self__
            self.contribute_popup.content.popup = self.contribute_popup
        self.contribute_popup.open()

    def _do_ai_popup(self):
        self.controls.timer.paused = True
        if not self.ai_settings_popup:
            self.ai_settings_popup = I18NPopup(
                title_key="ai settings", size=[dp(750), dp(830)], content=ConfigAIPopup(self)
            ).__self__
            self.ai_settings_popup.content.popup = self.ai_settings_popup
        self.ai_settings_popup.open()

    def _do_engine_recovery_popup(self, error_message, code):
        current_open = self.popup_open
        if current_open and isinstance(current_open.content, EngineRecoveryPopup):
            self.log(f"Not opening engine recovery popup with {error_message} as one is already open", OUTPUT_DEBUG)
            return
        popup = I18NPopup(
            title_key="engine recovery",
            size=[dp(600), dp(700)],
            content=EngineRecoveryPopup(self, error_message=error_message, code=code),
        ).__self__
        popup.content.popup = popup
        popup.open()

    def _do_tsumego_frame(self, ko, margin):
        from katrain.core.tsumego_frame import tsumego_frame_from_katrain_game

        if not self.game.stones:
            return

        black_to_play_p = self.next_player_info.player == "B"
        node, analysis_region = tsumego_frame_from_katrain_game(
            self.game, self.game.komi, black_to_play_p, ko_p=ko, margin=margin
        )
        self.game.set_current_node(node)
        if self.play_mode.mode == MODE_PLAY:
            self.play_mode.switch_ui_mode()  # go to analysis mode
        if analysis_region:
            flattened_region = [
                analysis_region[0][1],
                analysis_region[0][0],
                analysis_region[1][1],
                analysis_region[1][0],
            ]
            self.game.set_region_of_interest(flattened_region)
        engine = self.game.engines[node.next_player]
        if self.game.region_of_interest:
            # Game.play() と同じ2段構え: 全盤の高速解析で root 勝率を得てから、リージョン限定で本解析
            # （これがないと初期解析が全盤対象になり、枠外の詰め物エリアの手が最善手として表示される）
            deep_visits = self.game.region_analysis_visits
            node.analyze(engine, analyze_fast=True)
            node.analyze(
                engine,
                region_of_interest=self.game.region_of_interest,
                visits=deep_visits,
                time_limit=deep_visits is None,
                extra_settings=region_analysis_extra_settings(
                    deep_visits, self.game.region_analysis_wide_root_noise
                ),
                # ai:tsumego が候補手ごとの ownership を使う。詰碁キャプチャ経由
                # （deep_visits あり）のときだけ要求する
                ownership=True if deep_visits else None,
            )
        else:
            node.analyze(engine)
        self.update_state(redraw_board=True)

    def _apply_tsumego_region(self, analysis_region, board_size):
        """リージョンを設定し、全盤fast → リージョン限定の2段解析を発行する。

        analysis_region は tsumego_frame_board が返す ((imin, imax), (jmin, jmax))。
        この i は認識グリッド（tsumego_capture.classify_intersections）準拠の上origin
        （画面上でcyが下に増えるのに合わせて上から数えた行）。一方 KaTrain の
        Move.coords / set_region_of_interest が使う y は下origin
        （sgf_parser.Move.from_sgf の y = board_size - sgf_row_index - 1 と同じ変換）。
        ここで y = board_size - 1 - i に変換しないと縦方向が反転したリージョンになり、
        詰碁本体の一部がリージョン外に落ちて誤答の原因になる（実測で確認済みのバグ）。
        手動枠付け経路（_do_tsumego_frame）は game.board から作るため既に下origin i=y
        になっており、この変換は不要（対象が異なるので流用しない）。
        """
        node = self.game.current_node
        if self.play_mode.mode == MODE_PLAY:
            self.play_mode.switch_ui_mode()  # go to analysis mode
        if analysis_region:
            (imin, imax), (jmin, jmax) = analysis_region
            ymin, ymax = board_size - 1 - imax, board_size - 1 - imin  # 上origin i → 下origin y
            self.game.set_region_of_interest([jmin, jmax, ymin, ymax])
        engine = self.game.engines[node.next_player]
        if self.game.region_of_interest:
            # Game.play() と同じ2段構え: 全盤の高速解析で root 勝率を得てから、リージョン限定で本解析
            # （これがないと初期解析が全盤対象になり、枠外の詰め物エリアの手が最善手として表示される）
            deep_visits = self.game.region_analysis_visits
            node.analyze(engine, analyze_fast=True)
            node.analyze(
                engine,
                region_of_interest=self.game.region_of_interest,
                visits=deep_visits,
                time_limit=deep_visits is None,
                extra_settings=region_analysis_extra_settings(
                    deep_visits, self.game.region_analysis_wide_root_noise
                ),
                # ai:tsumego が候補手ごとの ownership を使う。詰碁キャプチャ経由
                # （deep_visits あり）のときだけ要求する
                ownership=True if deep_visits else None,
            )
        else:
            node.analyze(engine)
        self.update_state(redraw_board=True)

    # Win32 グローバルホットキー用の定数
    _HOTKEY_MODS = {"alt": 0x0001, "ctrl": 0x0002, "control": 0x0002, "shift": 0x0004, "win": 0x0008, "super": 0x0008}
    _HOTKEY_NAMED_KEYS = {
        "space": 0x20,
        "esc": 0x1B,
        "escape": 0x1B,
        "tab": 0x09,
        "enter": 0x0D,
        "return": 0x0D,
        "backspace": 0x08,
        "insert": 0x2D,
        "delete": 0x2E,
        "home": 0x24,
        "end": 0x23,
        "pageup": 0x21,
        "pagedown": 0x22,
        "up": 0x26,
        "down": 0x28,
        "left": 0x25,
        "right": 0x27,
    }
    _MOD_NOREPEAT = 0x4000  # 押しっぱなしの自動リピートで多重発火させない
    _WM_HOTKEY = 0x0312
    _TSUMEGO_HOTKEY_ID = 0xA71

    @classmethod
    def _parse_hotkey(cls, spec):
        """ホットキー文字列（f4 / ctrl+shift+g 等）を RegisterHotKey 用の (modifiers, 仮想キーコード) に変換する"""
        mods, key = 0, None
        for part in spec.lower().replace(" ", "").split("+"):
            if part in cls._HOTKEY_MODS:
                mods |= cls._HOTKEY_MODS[part]
            elif part:
                key = part
        if not key:
            raise ValueError(f"キー本体が指定されていません: {spec!r}")
        if re.fullmatch(r"f([1-9]|1[0-9]|2[0-4])", key):
            return mods, 0x6F + int(key[1:])  # VK_F1 = 0x70
        if key in cls._HOTKEY_NAMED_KEYS:
            return mods, cls._HOTKEY_NAMED_KEYS[key]
        if len(key) == 1:
            # 引数は WCHAR 値。argtypes を指定しないと ctypes が str をポインタに変換して必ず -1 になる
            user32 = ctypes.windll.user32
            user32.VkKeyScanW.argtypes = [ctypes.c_wchar]
            user32.VkKeyScanW.restype = ctypes.c_short
            scan = user32.VkKeyScanW(key)
            if scan != -1:
                return mods, scan & 0xFF  # 上位バイトのシフト状態は使わない（修飾キーは spec 側で指定する）
        raise ValueError(f"未対応のキー指定です: {spec!r}")

    def _setup_global_hotkeys(self):
        """詰碁キャプチャ・盤面監視・詰碁自動ループのグローバルホットキーを1本のメッセージループで登録する。

        各機能の enabled は**独立に評価する**。以前は tsumego_capture.enabled が偽だと
        関数ごと早期 return していたため、詰碁を使わないユーザーでは board_watch の
        ホットキーも登録されず、ログにも何も出なかった。
        """
        tsumego = self._config.get("tsumego_capture") or {}
        watch = self._config.get("board_watch") or {}
        autoloop = self._config.get("tsumego_autoloop") or {}
        if not tsumego.get("enabled", False) and not watch.get("enabled", False) and not autoloop.get("enabled", False):
            return
        if sys.platform != "win32":
            self.log("グローバルホットキー: Windows 専用機能のため登録しません", OUTPUT_INFO)
            return
        from katrain.core.tsumego_capture import ensure_dpi_awareness

        ensure_dpi_awareness()
        # 役割指定ホットキー: 枠の攻め方推定（極値票）は殺される側が盤端の極値線を占める辺の
        # 詰碁で構造的に反転し、測って直すことはできない（生盤 ownership・枠バランス・手番
        # フリップの3測定族すべて実測で分離不能＝spec 追記37）。アプリの問題文（黒先白死/
        # 黒先活）を見ているユーザーだけが役割を知っているので、押し分けで明示してもらう
        # 枠なしキャプチャ（hotkey_noframe）: 枠は認識石の bbox+margin の閉じた箱で、内側は
        # 設計上「盤の約半分」が上限（`capture_settings_for_frame_mode`）。箱の外に正解手が
        # ある問題では壁がその点を占めて打てない（case AG）。自動では判定できないので、
        # アプリの解答手順を見ているユーザーに押し分けてもらう。枠なしでは役割が読めない
        # （壁の色が無い＝`tsumego_solver_attacks` が None）ので役割指定との組合せは持たない
        specs = []
        if tsumego.get("enabled", False):
            for key, default, role, frameless, label in (
                ("hotkey", "f4", None, False, "自動推定"),
                ("hotkey_attack", "shift+f4", True, False, "黒が攻め方(殺す問題)"),
                ("hotkey_defend", "ctrl+f4", False, False, "黒が守り方(生きる問題)"),
                ("hotkey_noframe", "shift+ctrl+f4", None, True, "枠なし(正解手が枠の外に出る問題)"),
            ):
                specs.append((tsumego, "tsumego_capture", key, default, "_tsumego_capture_trigger", (role, frameless), label))
        if watch.get("enabled", False):
            # ホットキーは Theme.KEY_* と重ねないこと（RegisterHotKey はフォーカス窓から
            # キーを奪うので、重ねると KaTrain 本体のショートカットが黙って死ぬ）
            specs.append((watch, "board_watch", "hotkey", "ctrl+alt+d", "_board_watch_trigger", (), "盤面監視トグル"))
            # 観戦モード（spectate spec §4）。w は KEY_ANALYSIS_CONTROLS_EVAL だが ctrl なしのときだけ働く＝重ならない
            specs.append((watch, "board_watch", "spectate_hotkey", "ctrl+alt+w", "_spectate_trigger", (), "観戦モード トグル"))
            # 小窓（compact spec）。s は KEY_SAVE_GAME（ctrl+s）と KEY_ANALYZE_EXTRA_EQUALIZE だが、ctrl+alt+s とは別の組み合わせ
            specs.append((watch, "board_watch", "view_hotkey", "ctrl+alt+s", "_compact_trigger", (), "小窓の切り替え"))
            # アプリの盤への重ね描き（overlay spec）。e は KEY_ANALYSIS_CONTROLS_HINTS だが ctrl+alt+e とは別の組み合わせ。
            # ctrl+alt+z/x/c/v は使わない: 詰碁キャプチャをそこへ割り当て直している設定がある（マニュアル 07 の注記）
            specs.append((watch, "board_watch", "overlay_hotkey", "ctrl+alt+e", "_overlay_trigger", (), "重ね描きの切り替え"))
        if autoloop.get("enabled", False):
            # F キーは使わない（Theme.KEY_* と重なると KaTrain 本体のショートカットが黙って死ぬ）
            specs.append((autoloop, "tsumego_autoloop", "hotkey", "ctrl+alt+a", "_autoloop_trigger", (), "詰碁自動ループ トグル"))
        hotkeys = []
        taken = {}  # (修飾キー, キー) → 先に登録する機能の名前
        for settings, feature, key, default, handler, args, label in specs:
            spec = settings.get(key, default)
            if not spec:
                continue  # 空文字でそのキーだけ無効化できる
            if not hasattr(self, handler):
                # ハンドラ未実装（実装が別タスクで、それより先にこの表だけ来ている等）。
                # このホットキーだけ登録せず、他の機能のホットキーは巻き込まない
                self.log(f"{feature}: ホットキー {spec}（{label}）のハンドラ {handler} が未実装のため登録しません", OUTPUT_INFO)
                continue
            try:
                mods, vk = self._parse_hotkey(spec)
            except ValueError as e:
                self.log(f"{feature}: ホットキー設定({key})が不正です: {e}", OUTPUT_ERROR)
                continue
            other = taken.setdefault((mods, vk), label)
            if other != label:
                # RegisterHotKey の失敗は「他のアプリ」と区別が付かないので、KaTrain の中の重複はここで名指しする
                self.log(
                    f"{feature}: ホットキー {spec}（{label}）は KaTrain の「{other}」と同じキーのため登録しません"
                    f"（config.json の {feature}/{key} を変えてください）",
                    OUTPUT_ERROR,
                )
                continue
            hotkeys.append((self._TSUMEGO_HOTKEY_ID + len(hotkeys), spec, mods, vk, (handler, args), label, feature))
        if not hotkeys:
            return
        self._tsumego_capture_busy = False
        self._board_watch_busy = False
        threading.Thread(target=self._global_hotkey_loop, args=(hotkeys,), daemon=True).start()

    def _global_hotkey_loop(self, hotkeys):
        """RegisterHotKey で登録し、専用スレッドのメッセージループで WM_HOTKEY を待つ。

        以前は keyboard パッケージの WH_KEYBOARD_LL フックを使っていたが、フックのコールバックが
        LowLevelHooksTimeout（レジストリ未設定なら既定 300ms）を超えると Windows がフックを黙って
        チェーンから外す。KaTrain では Kivy 描画や KataGo 解析結果の処理で GIL が長く握られることが
        あり、それに巻き込まれてホットキーが突然無反応になっていた（listen スレッドは GetMessage
        ループのまま生き続けるので、プロセスを外から見ても異常に見えないのが厄介だった）。
        RegisterHotKey なら WM_HOTKEY がこのスレッドのメッセージキューに積まれるため取りこぼさない。
        役割指定ホットキー（黒が攻め方/守り方）と枠なしキャプチャも同じループで待ち、
        msg.wParam（ホットキーID）でどのキーが押されたかを見分けて (役割, 枠なし) を
        キャプチャに渡す。
        """
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        registered = []
        for hotkey_id, spec, mods, vk, action, label, feature in hotkeys:
            if not user32.RegisterHotKey(None, hotkey_id, mods | self._MOD_NOREPEAT, vk):
                self.log(
                    f"{feature}: ホットキー {spec}（{label}）の登録に失敗しました"
                    f"（他のアプリが同じキーを使用している可能性があります）",
                    OUTPUT_ERROR,
                )
                continue
            registered.append((hotkey_id, spec, action, label, feature))
        if not registered:
            return
        # 画面のショートカット一覧（widgets/shortcut_hints.py）。登録できたキーだけを出す
        shown = {action: spec for _id, spec, action, _label, _feature in registered}
        Clock.schedule_once(lambda _dt: setattr(self, "global_hotkeys", shown), 0)
        actions = {hotkey_id: action for hotkey_id, _spec, action, _label, _feature in registered}
        for feature in sorted({f for *_rest, f in registered}):
            entries = [(spec, label) for _id, spec, _action, label, f in registered if f == feature]
            self.log(
                f"{feature}: ホットキー " + " / ".join(f"{spec}={label}" for spec, label in entries) + " を登録しました",
                OUTPUT_INFO,
            )
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == self._WM_HOTKEY and msg.wParam in actions:
                    # キャプチャ中もメッセージループを止めないよう、実処理は作業スレッドに投げる
                    # ここは try で囲む: ハンドラ探索/スレッド起動そのものが失敗しても
                    # このメッセージループ（＝他の全ホットキー）を巻き込まない。
                    # スレッド本体で起きた例外はここまで届かない（別スレッドなので分離済み）。
                    try:
                        handler, args = actions[msg.wParam]
                        threading.Thread(target=getattr(self, handler), args=args, daemon=True).start()
                    except Exception as e:
                        self.log(f"グローバルホットキー: ディスパッチに失敗しました: {e}", OUTPUT_ERROR)
        finally:
            for hotkey_id, _spec, _action, _label, _feature in registered:
                user32.UnregisterHotKey(None, hotkey_id)

    def _compact_trigger(self):
        """小窓の切り替え（board_watch/view_hotkey・既定 ctrl+alt+s）。ワーカースレッドなので Kivy スレッドへ回す"""
        Clock.schedule_once(lambda _dt: self.compact_toggle_page(), 0)

    def _overlay_trigger(self):
        """重ね描きの切り替え（board_watch/overlay_hotkey・既定 ctrl+alt+e）。ワーカースレッドなので Kivy スレッドへ回す"""
        Clock.schedule_once(lambda _dt: self.overlay_toggle(), 0)

    def _tsumego_capture_trigger(self, black_to_attack=None, frameless=False, force=False):
        # ホットキースレッドが起こした作業スレッドで実行される。
        # 認識までここで行い、盤面への反映はメッセージループに投げる
        # force=True はホットキー連打防止のデバウンスを飛ばす（自動ループが次の問題を出した直後に
        # 呼ぶため。人間の連打と違い、前回のキャプチャから2秒未満でも意図した1回である）
        # 戻り値は「実際にキャプチャを起動したか」。自動ループはこれが False なら CAPTURING に
        # 入らず AWAIT に留まる（入ると誰も problem_ready を出さないまま締切まで待つことになる）
        from katrain.core.tsumego_capture import CaptureError, capture_board_view

        now = time.time()
        if not force and now - getattr(self, "_tsumego_capture_last_trigger", 0.0) < 2.0:
            return False
        self._tsumego_capture_last_trigger = now
        if getattr(self, "_tsumego_capture_busy", False):
            return False
        self._tsumego_capture_busy = True
        try:
            self.compact_guard_capture()
            settings = self._config.get("tsumego_capture") or {}
            try:
                view = capture_board_view(settings)
                ko = settings.get("frame_ko", False)
                margin = int(settings.get("frame_margin", 4))
            except CaptureError as e:
                self._tsumego_capture_failed(f"詰碁キャプチャ失敗: {e}")
                return True
            except Exception as e:
                self._tsumego_capture_failed(f"詰碁キャプチャで予期しないエラー: {e}")
                return True
            if view.kind == "web_full" and len(view.grid) == 19:
                # Web サイトの 19 路全体表示は詰碁ではなく盤面把握（最善手）問題なので、枠・リージョン・
                # 詰碁戦略を通さず通常モードの解析に回す（ユーザー要件 2026-08-13）。9/13 路は盤が小さく
                # モバイル風レイアウトでは詰碁でも全体表示になるため、全体表示でも詰碁経路に回す
                # （ユーザー要件 2026-08-13 追記2）
                self("capture-fullboard-apply", view.grid)
                return True
            capture_note = None
            if view.kind == "web_partial":
                capture_note = "Web盤面認識（部分表示）: 切れている辺=" + ",".join(view.cropped_sides) + (
                    "・盤サイズは候補からのフォールバック推定" if view.size_fallback else ""
                )
            elif view.kind == "web_full":
                capture_note = f"Web盤面認識（全体表示・{len(view.grid)}路）: 19路ではないため詰碁経路で出題"
            # watchable: BlueStacks 型の全面盤だけ監視できる（AppBoardReader は Web 盤面の
            # 格子線＋ラベルOCR を持たない）。spec 2026-08-22 §3.1
            self(
                "tsumego-capture-apply", view.grid, ko, margin, black_to_attack, frameless,
                capture_note=capture_note, view_kind=view.kind,
            )
            return True
        finally:
            self._tsumego_capture_busy = False

    def _tsumego_region_wide_root_noise(self, settings):
        try:
            return float(settings.get("region_wide_root_noise", REGION_ANALYSIS_WIDE_ROOT_NOISE))
        except (TypeError, ValueError):
            return REGION_ANALYSIS_WIDE_ROOT_NOISE

    def _choose_tsumego_frame(self, grid, komi, ko, margin, settings, black_to_attack_p=None):
        """設定の frame_ko とその反転で枠を張り、root スコアがバランスの取れた方を採用する。

        black_to_attack_p は役割指定ホットキー由来の明示指定。None なら従来どおり
        tsumego_frame_stones 内の guess_black_to_attack に委ねる（自動推定の経路は不変）。

        ko_p は「攻め方と守り方のどちらにコウダテ形を与えるか」の切り替えで、正解がコウ止まりの
        問題では攻め方に渡さないと守り側の無条件生きになる（＝正解手が価値を失う）。どちらが
        正しいかは問題ごとに違うため、両方を短い解析にかけて枠の設計目標（攻め方成功=5目勝ち）に
        近い方を選ぶ。解析できない場合は設定値の枠をそのまま使う。

        どの枠でも手番側（解く側）の本体石が開始時点で死と読まれる場合は None を返し、呼び出し側が
        枠なしで出題する。必ず正解手がある詰碁で開始時点から全滅はあり得ないので、それは枠が問題を
        壊しているサイン。枠バランスでは検出できない（`frame_destroys_problem` の説明を参照）。
        ただし死と出た枠はそのまま捨てず、frame_validity_visits で読み直して確かめる（生き問題は
        手番側の石そのものが戦いの対象なので、trial visits では有効な枠も死と読まれる）。
        """
        from katrain.core.tsumego_frame import (
            FRAME_BALANCE_WARN_DISTANCE,
            FRAME_VALIDITY_VISITS,
            FRAME_VALIDITY_WIDE_ROOT_NOISE,
            frame_balance_distance,
            frame_validity_verdicts,
            guess_black_to_attack_for_board,
            offence_to_win,
            pick_balanced_frame,
            solver_core_points,
            tsumego_frame_board,
        )

        # 役割は問題の性質そのものなのに、盤面から確実には読めない（極値票は辺の詰碁で反転し、
        # 測定でも選べない）。どちらの役割で枠を張ったかを必ずログに残し、誤答調査で最初に
        # 疑えるようにする
        guessed_role = guess_black_to_attack_for_board(grid, komi, margin)
        if black_to_attack_p is None:
            self.log(
                f"tsumego_capture: 枠の役割推定: 黒が攻め方={guessed_role}"
                f"（誤りなら役割指定ホットキー hotkey_attack / hotkey_defend で撮り直せます）",
                OUTPUT_INFO,
            )
        else:
            note = "推定と一致" if guessed_role == black_to_attack_p else f"推定 {guessed_role} を上書き"
            self.log(
                f"tsumego_capture: 役割指定: 黒が攻め方={black_to_attack_p}（ホットキー、{note}）", OUTPUT_INFO
            )

        candidates = []
        for ko_p in (bool(ko), not ko):
            try:
                board, region = tsumego_frame_board(
                    grid, komi, True, ko_p=ko_p, margin=margin, black_to_attack_p=black_to_attack_p
                )
            except Exception as e:  # 枠が張れない盤（コアが大きすぎる等）は候補から外すだけ
                self.log(f"tsumego_capture: 枠(ko={ko_p})を作れませんでした: {e}", OUTPUT_INFO)
                continue
            if any(board == prev_board for _, prev_board, _ in candidates):
                continue  # コウダテ形が置けない盤では両者が同一になる
            candidates.append((ko_p, board, region))
        if not candidates:
            return tsumego_frame_board(
                grid, komi, True, ko_p=ko, margin=margin, black_to_attack_p=black_to_attack_p
            )  # 例外は呼び出し側へ
        if not settings.get("frame_ko_auto", True):
            candidates = candidates[:1]  # コウダテの自動選択はしないが、本体石の死活は確かめる
        try:
            trial_visits = int(settings.get("frame_ko_trial_visits", 400))
        except (TypeError, ValueError):
            trial_visits = 400
        try:
            validity_visits = int(settings.get("frame_validity_visits", FRAME_VALIDITY_VISITS))
        except (TypeError, ValueError):
            validity_visits = FRAME_VALIDITY_VISITS

        def read_start(candidate, visits):
            """枠候補の裁定クエリを発行だけして待たない（結果とログは read_finish）。

            読み直し（visits != trial_visits）は wideRootNoise=0 で撃つ。wRN は着手選択で候補を
            広げるための設定で、「手番側が生きているか」の裁定では探索が critical line に
            集中できず読みが二峰性になる（`FRAME_VALIDITY_WIDE_ROOT_NOISE`）
            """
            ko_p, board, region = candidate
            retry = visits != trial_visits
            stones = solver_core_points(grid, board, region)
            return self._tsumego_frame_solver_reading_start(
                board,
                komi,
                region,
                visits,
                settings,
                stones,
                f"ko={ko_p}",
                retry=retry,
                wide_root_noise=FRAME_VALIDITY_WIDE_ROOT_NOISE if retry else None,
            )

        def read_finish(started):
            lead, solver_own = self._tsumego_frame_solver_reading_finish(started)
            return lead, solver_own, started["stone_count"]

        def read(candidate, visits):
            return read_finish(read_start(candidate, visits))

        def read_batch(jobs):
            # 独立な裁定クエリを全部発行してから順に回収する（KataGo は numAnalysisThreads=4 で
            # 並列処理できる）。クエリ内容・採否の意味論は1本ずつと同一（frame_validity_verdicts 側で保存）
            started = [read_start(candidate, visits) for candidate, visits in jobs]
            return [read_finish(s) for s in started]

        speculative = {}

        def on_reread_start():
            # 全枠死のときだけ使う「枠なし比較読み」を、読み直しと並行して投機発行しておく
            # （使わなければ捨てる。コストは遊んでいた GPU 時間だけ）
            board_fl, region_fl = self._tsumego_frameless_board(grid, settings, quiet=True)
            if region_fl is None:
                return  # リージョン縮退盤は投機読みしない（本当に枠なし経路に落ちた時に通常経路が警告つきで読む）
            stones_fl = solver_core_points(grid, board_fl, region_fl)
            speculative["frameless"] = self._tsumego_frame_solver_reading_start(
                board_fl, komi, region_fl, trial_visits, settings, stones_fl, "枠なし"
            )

        scored, destroyed = [], []
        verdicts = frame_validity_verdicts(
            candidates,
            read,
            trial_visits,
            validity_visits,
            read_batch=read_batch,
            on_reread_start=on_reread_start,
        )
        skipped_reread = any(not v.destroys for v in verdicts)
        for verdict in verdicts:
            if len(verdict.readings) > 1:  # 浅い読みで死と出て読み直した枠だけ結論を明示する
                self.log(
                    f"tsumego_capture: 枠(ko={verdict.ko_p})の採否は{verdict.visits}visitsの読みで"
                    f"{'壊れ' if verdict.destroys else '有効（枠を使います）'}",
                    OUTPUT_INFO,
                )
            elif verdict.destroys and skipped_reread:
                self.log(
                    f"tsumego_capture: 枠(ko={verdict.ko_p})は浅い読みで死と出ましたが、"
                    f"先に有効な枠が見つかったので読み直しは省略しました"
                    f"（並列で読み直しが走っていた場合、その結果は採否に使いません）",
                    OUTPUT_INFO,
                )
            if verdict.destroys:
                destroyed.append(verdict.ko_p)
                continue
            scored.append((verdict.ko_p, verdict.board, verdict.region, verdict.lead))
        if not scored:
            # 枠なし側は深さにほぼ不感なので trial の浅い読みで比較する（`frame_over_frameless`）
            rescued = self._tsumego_frame_beats_frameless(
                grid, komi, settings, verdicts, trial_visits, started=speculative.get("frameless")
            )
            if rescued is None:
                self.log(
                    f"tsumego_capture: 枠(ko={'/'.join(str(k) for k in destroyed)})では手番側の石が開始時点で"
                    f"死と読まれます。必ず正解手がある詰碁でこれは起こり得ないので、枠が問題を壊していると"
                    f"判断して枠なしで出題します"
                    + (
                        "（役割推定の反転でも同じ症状になります。役割指定ホットキーでの撮り直しを検討してください）"
                        if black_to_attack_p is None
                        else ""
                    ),
                    OUTPUT_INFO,
                )
                return None
            self.log(
                f"tsumego_capture: どの枠も壊れ判定ですが、枠なし盤のほうが手番側の石を死と読むため"
                f"（{rescued.ownership / max(1, rescued.stone_count):+.2f}/子 の ko={rescued.ko_p} を採用）"
                f"枠を使います",
                OUTPUT_INFO,
            )
            scored = [(rescued.ko_p, rescued.board, rescued.region, rescued.lead)]
        best = pick_balanced_frame(scored)
        if best is None:
            return scored[0][1], scored[0][2]
        if best[0] != candidates[0][0]:
            self.log(f"tsumego_capture: 枠バランスが良い ko={best[0]} の枠を採用します", OUTPUT_INFO)
        distance = frame_balance_distance(best[3])
        if distance > FRAME_BALANCE_WARN_DISTANCE:
            # 大型詰碁ではリージョン内の空き地がまるごと片側の地になり、この枠の設計
            # （攻め方成功 = offence_to_win 目勝ち）が成立しない。絶対スコアに依る判定
            # （既に成功・コウ勝ち前提）が効かなくなるので、黙って進めずに知らせる
            self.log(
                f"tsumego_capture: 警告 枠バランスが設計目標から離れています"
                f"（root={best[3]:+.2f}目 / 目標±{offence_to_win}目, 距離{distance:.1f}）。"
                f"絶対スコアに依る判定は信頼できません。frame_margin を変えて再キャプチャすると"
                f"改善する場合があります"
                + (
                    "。役割推定の反転でも同じ症状になります（実測 case X: 距離47）。アプリの問題文と"
                    "推定役割が食い違うなら役割指定ホットキーで撮り直してください"
                    if black_to_attack_p is None
                    else ""
                ),
                OUTPUT_INFO,
            )
        return best[1], best[2]

    def _tsumego_frame_beats_frameless(self, grid, komi, settings, verdicts, visits, started=None):
        """全枠が壊れ判定のとき、枠なし盤より手番側の本体石が生きている枠があれば返す。

        枠なしは安全側のフォールバックではない（リージョン外が丸ごと相手の地になる）ので、
        捨てる先を測ってから捨てる。実測 case N: 枠なし -0.75/子 に対し有効な枠は +0.42〜+0.95/子

        `started` は読み直しフェーズと並行して投機発行しておいた枠なし読み（あれば回収するだけ）
        """
        from katrain.core.tsumego_frame import frame_over_frameless, solver_core_points

        if started is None:
            board, region = self._tsumego_frameless_board(grid, settings)
            stones = solver_core_points(grid, board, region)
            started = self._tsumego_frame_solver_reading_start(
                board, komi, region, visits, settings, stones, "枠なし"
            )
        _lead, solver_own = self._tsumego_frame_solver_reading_finish(started)
        return frame_over_frameless(verdicts, solver_own, started["stone_count"])

    def _tsumego_frame_solver_reading_start(
        self, board, komi, region, visits, settings, stones, label, retry=False, wide_root_noise=None
    ):
        """裁定クエリを発行だけして待たないコンテキストを返す（結果とログは finish 側）。

        独立なクエリを全部発行してから回収すると、KataGo（numAnalysisThreads=4）が並列に
        処理して待ちが最長1本ぶんに縮む。クエリ内容は1本ずつ撃つのと同一。
        """
        return {
            "handle": self._tsumego_frame_trial_start(board, komi, region, visits, settings, wide_root_noise),
            "board": board,
            "stones": stones,
            "stone_count": len(stones),
            "visits": visits,
            "retry": retry,
            "label": label,
        }

    def _tsumego_frame_solver_reading_finish(self, started):
        """start したクエリを回収し、root スコアと「手番側の本体石」ownership 合計をログに出す"""
        from katrain.core.utils import var_to_grid

        board, stones, visits, retry, label = (
            started["board"],
            started["stones"],
            started["visits"],
            started["retry"],
            started["label"],
        )
        lead, ownership = self._tsumego_frame_trial_wait(started["handle"])
        own_grid = var_to_grid(ownership, (len(board[0]), len(board))) if ownership else None
        solver_own = sum(own_grid[y][x] for x, y in stones) if own_grid else None
        self.log(
            f"tsumego_capture: 枠バランス試算 {label}"
            + (f"（{visits}visits で読み直し）" if retry else "")
            + f": root={'解析失敗' if lead is None else f'{lead:+.2f}目'}"
            + (
                ""
                if solver_own is None
                else f" / 手番側の本体石{len(stones)}子={solver_own:+.2f}"
                f"（{solver_own / max(1, len(stones)):+.2f}/子）"
            ),
            OUTPUT_INFO,
        )
        return lead, solver_own

    def _tsumego_frame_solver_reading(
        self, board, komi, region, visits, settings, stones, label, retry=False, wide_root_noise=None
    ):
        """盤の root スコアと「手番側の本体石」ownership 合計を測ってログに出す。取れなければ None"""
        return self._tsumego_frame_solver_reading_finish(
            self._tsumego_frame_solver_reading_start(
                board, komi, region, visits, settings, stones, label, retry=retry, wide_root_noise=wide_root_noise
            )
        )

    def _tsumego_frameless_board(self, grid, settings, quiet=False):
        """枠なしで出題する盤とリージョン。認識結果そのままで1子も書き換えない。

        `quiet` は投機的な比較読み（`on_reread_start`）用: 枠が採用されるキャプチャでは
        枠なし盤は出題されないので、リージョン縮退の ERROR 警告を出さない（実際に枠なしで
        出題する経路が改めて quiet なしで呼び、そのとき警告が出る）
        """
        from katrain.core.tsumego_frame import frameless_region

        try:
            pad = max(0, int(settings.get("region_pad", 1)))
        except (TypeError, ValueError):
            pad = 1
        analysis_region = frameless_region(grid, pad)
        if analysis_region is None and not quiet:
            # Noneのまま進めると解析リージョンが無い＝全盤解析になり、この機能が防ごうと
            # している状態そのものに陥る。A/Bテスト中はエンジンの誤判定と見分けがつかず
            # 気づけないため、ここで明示的に警告する（region_padが盤外まで広すぎる、
            # または石クラスタが検出できず全石bboxに退化した等が原因）
            self.log(
                f"tsumego_capture: 解析リージョンを絞り込めなかったため全盤を解析します。"
                f"AIの着手が詰碁の正解手と一致しないことがあります（region_pad={pad} を確認してください）",
                OUTPUT_ERROR,
            )
        return grid, analysis_region

    def _tsumego_frame_trial_start(self, board, komi, analysis_region, visits, settings, wide_root_noise=None):
        """枠の採否判定用クエリを発行だけして待たない。ハンドル（dict）を返す。取れなければ None"""
        from katrain.core.tsumego_capture import grid_to_sgf

        engine = self.engine
        if engine is None:
            return None
        try:
            node = KaTrainSGF.parse_sgf(grid_to_sgf(board, komi=komi))
        except Exception as e:
            self.log(f"tsumego_capture: 枠バランス試算のSGF化に失敗しました: {e}", OUTPUT_INFO)
            return None
        # grid_to_sgf は RU を出さない。BaseGame は未指定なら設定のルールを入れるが、ここは
        # Game を作る前なので自分で入れる（未指定だと engine 既定の japanese になり、
        # 面積計算前提の枠のスコアが 25 目規模でずれる）
        node.set_property("RU", self.config("game/rules"))
        region = None
        if analysis_region:
            (imin, imax), (jmin, jmax) = analysis_region
            region = [jmin, jmax, len(board) - 1 - imax, len(board) - 1 - imin]
        result = {}
        engine.request_analysis(
            node,
            callback=lambda analysis, partial_result: (
                None
                if partial_result
                else result.setdefault(
                    "done", (analysis["rootInfo"]["scoreLead"], analysis.get("ownership"))
                )
            ),
            error_callback=lambda error: result.setdefault("error", error),
            visits=visits,
            time_limit=False,
            ownership=True,  # 手番側の本体石が生きているかの判定に使う
            region_of_interest=region,
            extra_settings=region_analysis_extra_settings(
                visits,
                self._tsumego_region_wide_root_noise(settings) if wide_root_noise is None else wide_root_noise,
            ),
        )
        return result

    def _tsumego_frame_trial_wait(self, result, timeout=30.0):
        """start したクエリの完了を待って (scoreLead, ownership) を返す。取れなければ (None, None)"""
        if result is None:
            return None, None
        engine = self.engine
        deadline = time.time() + timeout
        while "done" not in result and "error" not in result and time.time() < deadline:
            time.sleep(0.05)
            try:
                engine.check_alive(exception_if_dead=True)
            except Exception as e:
                self.log(f"tsumego_capture: 枠バランス試算中にエンジンが停止しました: {e}", OUTPUT_INFO)
                return None, None
        return result.get("done", (None, None))

    def _tsumego_frame_trial(self, board, komi, analysis_region, visits, settings, wide_root_noise=None, timeout=30.0):
        """枠の採否判定用に root の scoreLead と ownership を取る。取れなければ (None, None)"""
        return self._tsumego_frame_trial_wait(
            self._tsumego_frame_trial_start(board, komi, analysis_region, visits, settings, wide_root_noise),
            timeout=timeout,
        )

    def _tsumego_capture_failed(self, message):
        """失敗をターミナルと GUI の両方に出す（作業スレッドから呼ばれるため GUI 更新は Clock 経由）"""
        self.log(message, OUTPUT_ERROR)
        Clock.schedule_once(lambda _dt: self.controls.set_status(message, STATUS_ERROR, check_level=False), 0)
        self._autoloop_capture_failed(message)

    def _autoloop_capture_failed(self, message):
        """自動ループへ「この出題は取り込めなかった」を伝える。

        キャプチャが失敗しても止まらず、わざと1手打って収穫（アプリの正解手順の取り込み）に
        回すため、失敗そのものをイベントとして渡す。**盤への反映側（`_do_tsumego_capture_apply`）の
        早期 return からも呼ぶこと** — 呼ばないとコントローラは problem_ready を待ち続け、
        capture_timeout ぶん空回りしてから CAPTURE_FAILED に落ちる
        """
        autoloop = getattr(self, "_autoloop", None)
        if autoloop is not None:
            autoloop.on_capture_failed(message)

    def _board_watch_status(self, kind, text):
        """監視バナーを更新する（ワーカースレッドから呼ばれるため Clock 経由）"""

        def _set(_dt):
            self.board_watch_status = kind
            self.board_watch_detail = text

        Clock.schedule_once(_set, 0)

    def _board_watch_game_status(self, kind, text):
        """対局監視の BoardWatcher.on_status。AI の戦略が盤の路数に対応していない間は「監視中」を警告に差し替える。

        戦略と盤は Kivy スレッドで毎回読み直す＝監視中に戦略を変えれば、次に「監視中」が出る周（次の着手）で緑に戻る
        """
        from katrain.core.board_watch import strategy_board_len, strategy_size_warning, watch_status_with_size_warning

        def _set(_dt):
            ai_subtypes = [info.player_subtype for info in self.players_info.values() if info.ai]
            warning = None
            if len(ai_subtypes) == 1 and self.game is not None:
                subtype = ai_subtypes[0]
                warning = strategy_size_warning(i18n._(subtype), strategy_board_len(subtype), max(self.game.board_size))
            self.board_watch_status, self.board_watch_detail = watch_status_with_size_warning(kind, text, warning)

        Clock.schedule_once(_set, 0)

    def _board_watch_ahead(self, move):
        """「KaTrain が打ったがアプリにまだ無い手」(i, j) or None。アプリ盤の交点の上に輪を出す／消す。

        監視スレッド（BoardWatcher.on_ahead＝ahead の間は毎周・解消で1回 None）と `_do_ai_move`
        （着手と同時）の両方から呼ばれる。輪の座標は reader がキャッシュする窓矩形＋盤矩形から
        毎回引き直すので、アプリの窓が動いても次の周で追い直す。ScreenMarker はスレッド安全。

        同じ交点へマウスカーソルも運ぶ（screen_cursor・spec 追記8）。輪とは独立した設定
        （board_watch/move_cursor）で、輪「表示しない」でもカーソルだけ運べる。毎周呼ばれるので
        カーソル側は CursorParker が「新しい手のとき1回だけ」に間引く（貼り付き防止）
        """
        from katrain.core.move_difficulty import current_move_ring_kind
        from katrain.core.screen_marker import difficulty_ring_color, ring_color

        cfg = self._config.get("board_watch") or {}
        reader = getattr(self, "_board_watch_reader", None)
        point = reader.screen_point(*move) if (move is not None and reader is not None) else None
        marker = getattr(self, "_board_watch_marker", None)
        lettered = []  # 字のある輪が出る交点＝重ね描きは数字を省く
        ringed = []  # 輪が出る交点＝重ね描きは丸の縁を省き、字が無ければ数字を必ず出す
        if marker is not None:
            color = ring_color(cfg.get("highlight_color"))  # None ＝設定「表示しない」
            if color is not None and cfg.get("highlight_difficulty"):
                # 局面の難しさで塗り分ける（spec 追記11）。判定は着手ノードに1回だけ記憶されるので、
                # 着手直後・監視スレッドの毎周・設定変更のどこから呼んでも同じ色（ちらつかない）
                kind = current_move_ring_kind(self.game, move, log=lambda message: self.log(message, OUTPUT_INFO))
                color = difficulty_ring_color(cfg.get("highlight_color"), kind)
            if point is None or color is None:
                marker.hide()
            else:
                marker.show(self._board_watch_marks(cfg, reader, move, point, color, lettered, ringed))
                ringed = ringed or [tuple(move)]  # 決定手の輪だけのとき
        self.overlay_set_rings(lettered, ringed)
        parker = getattr(self, "_board_watch_cursor", None)
        if parker is not None:
            parker.park(move, point, enabled=bool(cfg.get("move_cursor", False)))

    def _board_watch_marks(self, cfg, reader, move, point, color, lettered=None, ringed=None):
        """輪の一覧 [(x, y, セル幅, 字, 太い輪か, 色)]。先頭が決定手（今までの輪）。

        候補の表示（設定 highlight_candidates・spec 追記15）が ON で、輪の指す手が AI の最終手なら、最善手（最）・
        第一感（感）・人間らしい手（人・第一感と違うときだけ）を細い輪で足し、決定手が罠なら「罠」と書く。
        同じ点の役割は1つの輪にまとめる。ほかの候補は難易度で塗り分けず設定色のまま。
        重ね描きの「候補」が出ていて設定 highlight_letters が OFF なら、字の代わりに輪の形で示す（spec 追記20）。
        lettered / ringed（リスト）を渡すと、字を書いた輪 / 候補の表示で出したすべての輪の交点を足す。
        """
        from katrain.core.board_overlay import ring_shapes_enabled
        from katrain.core.board_watch import ring_candidates_enabled
        from katrain.core.move_candidates import CANDIDATE_MAX_LOSS, current_move_marks, mark_shape
        from katrain.core.screen_marker import ring_color

        decision_only = [(*point, "", True, color)]
        if not ring_candidates_enabled(cfg):
            return decision_only
        game = self.game
        last = getattr(getattr(game, "current_node", None), "move", None)
        if last is None or not self.players_info[last.player].ai:
            return decision_only  # 人間側の手（KaTrain の盤で直接打った等）には候補を出さない
        try:
            max_loss = float(cfg.get("candidates_max_loss", CANDIDATE_MAX_LOSS))
        except (TypeError, ValueError):
            max_loss = CANDIDATE_MAX_LOSS
        marks = current_move_marks(game, move, max_loss=max_loss, log=lambda message: self.log(message, OUTPUT_INFO))
        if not marks:
            return decision_only
        base = ring_color(cfg.get("highlight_color"))
        out, shapes = [], ring_shapes_enabled(cfg)
        for (i, j), text, decision in marks:
            if shapes:
                text = mark_shape(text, decision)
                if text is None:
                    continue
            at = point if decision else reader.screen_point(i, j)
            if at is not None:
                out.append((*at, text, decision, color if decision else base))
                if ringed is not None:
                    ringed.append((i, j))
                if text and not shapes and lettered is not None:
                    lettered.append((i, j))
        return out or decision_only

    def _board_watch_highlight_refresh(self):
        """設定画面で強調表示（輪の色・カーソル移動）が変わった。対局監視が走っていれば今の ahead に当て直す"""
        watcher = getattr(self, "_board_watcher", None)
        if watcher is None or getattr(self, "_board_watch_kind", None) != "game":
            return
        # 難易度の色分けを途中で ON/OFF したら、フラグを張り直して今の局面から効かせる（spec 追記11）
        apply_game_watch_flags(self.game, self._config.get("board_watch"))
        self._board_watch_ahead(watcher.ahead_move)

    def _board_watch_marker_close(self):
        marker = getattr(self, "_board_watch_marker", None)
        self._board_watch_marker = None
        self._board_watch_cursor = None
        self._board_watch_reader = None
        self.overlay_close()
        if marker is not None:
            marker.close()

    def _board_watch_state(self):
        """監視スレッドが読む KaTrain 側のスナップショット（判定は board_watch 側で行う）"""
        from katrain.core.board_watch import (
            WatchState,
            candidate_swap_enabled,
            move_to_grid,
            previous_app_grid,
            stones_to_grid,
        )
        from katrain.core.move_candidates import swap_targets
        from katrain.core.tsumego_solver_api import moves_from_node

        game = self.game
        if game is None:
            return None
        size_x, size_y = game.board_size
        if size_x != size_y:
            return None  # 長方形の盤は監視対象外
        node = game.current_node
        # game.stones はプロパティ自身が _lock を取る（呼び出し側でロックを取らない）
        grid = stones_to_grid(((s.coords, s.player) for s in game.stones), size_x)
        # ahead 判定の基準になる1手前の盤（root の配置＋最終手を除く着手列を再生する）。
        # 現盤と食い違ったら None が返り、board_watch 側が従来の逆再生判定に倒れる
        root_grid = stones_to_grid(((m.coords, m.player) for m in game.root.move_with_placements), size_x)
        previous = previous_app_grid(root_grid, moves_from_node(node), size_x, grid)
        last_move = None
        move = node.move
        if move is not None and move.coords is not None:  # パスは coords=None の Move
            i, j = move_to_grid(move.coords, size_x)
            last_move = (i, j, move.player)
        # 複数候補の表示（spec 追記15）: AI の最終手の代わりにアプリで打たれたら差し替える交点。
        # 候補は輪を出すとき（_board_watch_ahead）にノードへ書かれる＝輪が出ていない間は空
        swap_moves = ()
        if (
            last_move is not None
            and candidate_swap_enabled(self._config.get("board_watch"))
            and self.players_info[move.player].ai
        ):
            swap_moves = tuple(
                sorted(move_to_grid(Move.from_gtp(gtp).coords, size_x) for gtp in swap_targets(node))
            )
        to_play = node.next_player
        return WatchState(
            current_grid=grid,
            last_move=last_move,
            to_play=to_play,
            to_play_is_human=self.players_info[to_play].human,
            # AI が構造的に応手できない状態（分岐・終局・解析モード・リージョン残り）は
            # 盤面が一致していても無症状のデッドロックになるので、判定側へ渡して警告させる
            ai_can_respond=(
                self.play_analyze_mode == MODE_PLAY
                and not node.children
                and not game.end_result
                and game.region_of_interest is None
            ),
            move_number=node.depth,
            board_size=size_x,
            previous_grid=previous,
            swap_moves=swap_moves,
        )

    def _board_watch_idle_stopped(self, watcher):
        """監視スレッドが自動停止した（対局が auto_stop_sec 進まない・spec 追記9）あとの後始末。

        監視スレッドの on_idle_stop から Kivy スレッドへ回して呼ぶ（stop() は join するので
        監視スレッド自身からは呼べない）。バナーは監視スレッドが出し済み＝対局は STATUS_IDLE の
        お知らせ（ホットキー1押しで再開）、詰碁は tsumego_watch_status が消している。
        張り替え・手動停止とすれ違った古い監視なら何もしない（新しい監視を巻き添えで止めない）
        """
        if getattr(self, "_board_watcher", None) is not watcher:
            return
        kind = getattr(self, "_board_watch_kind", None)
        self._stop_board_watcher()
        if kind == "tsumego":
            self.log("tsumego_watch: 局面が進まないため白番の自動反映を停止しました", OUTPUT_INFO)
            # 詰碁ビューは右パネルが消えるので一時メッセージで知らせる（回答帳バナーは覆わない）
            self._tsumego_message("白番の自動反映を停止しました（局面が進まないため）", kind="info")
            return
        if kind == "waiting":
            self.log("board_watch: 盤面を認識できないまま時間が過ぎたため、開始待ちをやめました", OUTPUT_INFO)
            return
        self.log("board_watch: 対局が進まないため監視を自動停止しました", OUTPUT_INFO)

    def _stop_board_watcher(self, kinds=None):
        """走っている監視スレッドを止める。kinds を渡すとその種別のときだけ止める。

        戻り値は「実際に止めたか」。kinds=("tsumego",) は詰碁の白番自動反映だけを対象にする
        （対局監視モードを巻き添えで止めない）。
        """
        watcher = getattr(self, "_board_watcher", None)
        if watcher is None:
            return False
        if kinds is not None and getattr(self, "_board_watch_kind", None) not in kinds:
            return False
        watcher.stop()
        stopped_kind = getattr(self, "_board_watch_kind", None)
        self._board_watcher = None
        self._board_watch_kind = None
        self._board_watch_marker_close()
        if stopped_kind == "waiting":
            self._sync_engine_board_len()  # 次の対局に合わせていた KataGo を、開いている碁に合わせ直す
        if stopped_kind == "game":
            # 監視 OFF で先読み系のフラグも戻す（game.py の board_watch_* の契約）。戻さないと監視を
            # 止めた後も応手先読みや難解のヨセの Probe 省略が効き続ける。停止経路（ホットキー OFF・
            # 自動停止・詰碁の出題）はすべてここを通す＝止め方でフラグの戻り方が変わらない
            game = getattr(self, "game", None)
            if game is not None:
                clear_game_watch_flags(game)
        if stopped_kind == "spectate":
            # 観戦の監視を止める経路（他の監視・詰碁の開始など）はどれも観戦そのものを終える＝対局者設定を戻す
            self._spectate_end()
        return True

    def _tsumego_watch_state(self, watch_game):
        """詰碁監視スレッドが読む KaTrain 側のスナップショット（判定は board_watch 側で行う）。

        対局版（_board_watch_state）との差は2点だけ:
        (1) 比較基準が game.stones ではなく**アプリ盤の再現**（影グリッド）。枠は壁と充填を
            足すうえ drop_non_core_stones で枠外の非コア石を消すので、game.stones はアプリの
            盤と両方向にずれている。
        (2) ai_can_respond から region_of_interest 条件を落とす（詰碁では ROI が正常状態）。
            not node.children は**残す**＝回答帳の記録モードで undo 後に打ち直している間の
            誤注入を止める既存の安全弁。
        """
        from katrain.core.board_watch import WatchState, move_to_grid, previous_app_grid, replay_grid
        from katrain.core.tsumego_solver_api import moves_from_node

        game = self.game
        if game is None or game is not watch_game:
            return None  # 張り替え・停止と競合した瞬間
        if self.tsumego_recording:
            return None  # 回答帳の記録モード（undo 後の打ち直し）では注入しない
        base_grid = getattr(game, "tsumego_app_grid", None)
        if base_grid is None:
            return None
        size_x, size_y = game.board_size
        if size_x != size_y:
            return None  # 長方形の盤は監視対象外
        # node は1回だけ束縛し、以降は全部この node から読む（moves_from_node も含む）。
        # moves_from_game(game) のように game.current_node を別途読み直すと、その間に AI が
        # 着手した場合に影グリッドが node より1手遅れ、一過性の誤ったバナー警告が出る
        node = game.current_node
        moves = moves_from_node(node)
        current = replay_grid(base_grid, moves, size_x)
        if current is None:
            if not getattr(self, "_tsumego_watch_replay_warned", False):
                self._tsumego_watch_replay_warned = True  # 毎周は出さない（1問1回）
                self.log(
                    "tsumego_watch: アプリ盤を再現できないため監視を休止します"
                    "（枠が消した非コア石の位置に着手した可能性）",
                    OUTPUT_INFO,
                )
            return None
        last_move = None
        move = node.move
        if move is not None and move.coords is not None:  # パスは coords=None の Move
            i, j = move_to_grid(move.coords, size_x)
            last_move = (i, j, move.player)
        to_play = node.next_player
        return WatchState(
            current_grid=current,
            last_move=last_move,
            to_play=to_play,
            to_play_is_human=self.players_info[to_play].human,
            ai_can_respond=(
                self.play_analyze_mode == MODE_PLAY and not node.children and not game.end_result
            ),
            move_number=node.depth,
            board_size=size_x,
            # ahead 判定の基準（1手前のアプリ盤）。逆再生だけだと「白の応手が黒の最終手を
            # 取った」局面が ahead に化けて白が永久に注入されない（spec 2026-08-22 追記4）
            previous_grid=previous_app_grid(base_grid, moves, size_x, current),
        )

    def _start_tsumego_watch(self, settings, view_kind):
        """詰碁の白番自動反映を開始する（キャプチャ完了後・プレイヤー設定の検証後に呼ぶ）"""
        from katrain.core.board_watch import (
            AppBoardReader,
            BoardWatcher,
            grid_to_move,
            tsumego_watch_can_start,
            tsumego_watch_status,
            watch_settings_from_config,
        )

        # 実行中の監視の停止はゲート判定より**前**に行う。ゲートが不成立（watch_white が偽・
        # Web キャプチャ・auto_ai_black が偽）でも盤はもう詰碁に変わっているので、走ったままの
        # 監視（`_do_new_game` が止めない対局用を含む）は別の局面を見続けて毎周 Mismatch 警告を
        # 出し、回答帳バナーを覆い続ける。後ろに置くと成功パスでしか止まらない
        if self._stop_board_watcher():
            self.log("tsumego_watch: 詰碁を出題したため、実行中の監視を停止しました", OUTPUT_INFO)
            # バナーも一緒に消す（他の停止経路 `_do_new_game` / `_board_watch_trigger` と揃える）。
            # 消さないと、止めた監視が最後に出した警告文が `board_watch_detail` に残り、
            # gui.kv の TsumegoBookBanner は watch_detail を回答帳ステータスより優先表示するので
            # 回答帳バナーを覆ったままになる（しかも次の停止では `_board_watcher` が既に None で
            # `_do_new_game` 側の消去も走らないため、消える機会が無い）
            self._board_watch_status("", "")
        ok, reason = tsumego_watch_can_start(
            watch_white=settings.get("watch_white", True),
            view_kind=view_kind,
            auto_ai=settings.get("auto_ai_black", True),
            black_subtype=self.players_info["B"].player_subtype,
            white_is_human=self.players_info["W"].human,
        )
        if not ok:
            self.log(f"tsumego_watch: 白番の自動反映は開始しません（{reason}）", OUTPUT_DEBUG)
            return
        title = settings.get("window_title", "BlueStacks")
        sizes = [int(s) for s in (settings.get("board_sizes") or [9, 13, 19])]
        watch_game = self.game
        self._tsumego_watch_replay_warned = False
        # 詰碁では ahead（黒を打ったがまだアプリへタップしていない）が白の来る直前の状態
        active_kinds = ("in_sync", "ahead") if settings.get("watch_active_on_ahead", True) else ("in_sync",)

        def on_move(i, j, color, move_number, board_size):
            self("board-watch-play", grid_to_move(i, j, board_size), color, move_number)

        # AppBoardReader は構築時にキャプチャしない（最初の read() で盤矩形と盤サイズを
        # 確定する）ので、ここでメッセージループを画面キャプチャで塞がない
        watcher = BoardWatcher(
            capture_fn=AppBoardReader(title, sizes).read,
            get_state_fn=lambda: self._tsumego_watch_state(watch_game),
            on_move=on_move,
            on_status=lambda kind, text: self._board_watch_status(*tsumego_watch_status(kind, text)),
            settings=watch_settings_from_config(self._config.get("board_watch")),
            active_kinds=active_kinds,
            # 詰碁の停滞は in_sync（タップ済みなのに白が返らない）だけが異常。ahead はユーザーの
            # 思考時間そのもの、waiting も難問なら20秒かかりうる正常な待ちなので対象から外し、
            # 文面も「Enter で AI が着手します」（対局モード向け・詰碁では誤案内）から差し替える
            stall_kinds=("in_sync",),
            stall_text="アプリが白を返していないようです（アプリ側の盤を確認してください）",
            on_idle_stop=lambda: Clock.schedule_once(lambda _dt: self._board_watch_idle_stopped(watcher), 0),
        )
        self._board_watcher = watcher
        self._board_watch_kind = "tsumego"
        watcher.start()
        self.log("tsumego_watch: 白番の自動反映を開始しました", OUTPUT_INFO)
        # 回答帳がヒットした回はフラッシュを出さない。ヒット時は黒が 0.0 秒で即答するので
        # 「回答帳が効いている」ことは着手そのものが伝えており、ここで上書きすると情報量の多い
        # 回答帳バナー（黄=解答中 / 緑=再生完了 / 橙=記録外）を5秒隠すことになる。
        # ヒットしなかった回は、この通知が監視の開始を知る唯一の手段
        if getattr(watch_game, "tsumego_book_entry", None) is None:
            self._tsumego_message("白番の自動反映を開始しました", kind="info")

    def _board_watch_trigger(self, want=None):
        """ctrl+alt+d のワーカースレッド。OFF なら認識してから開始、ON なら停止する。

        want="start"/"stop" は小窓のボタン＝表示どおりの動作だけをする。停止は連打の間引き（2秒）に掛けない。
        盤がまだ読めなければ開始待ちに入る（_do_board_watch_wait）。待っている間のトグルは停止＝取り消し
        """
        from katrain.core.board_watch import AppBoardReader, confirmed_near_color, watch_toggle_action

        now = time.time()
        watcher = getattr(self, "_board_watcher", None)
        if want is not None and (watcher is not None) != (want == "stop"):
            return  # もうその状態になっている
        if want != "stop" and now - getattr(self, "_board_watch_last_trigger", 0.0) < 2.0:
            return
        self._board_watch_last_trigger = 0.0 if want == "stop" else now  # ボタンで止めた直後の開始は待たせない
        if getattr(self, "_board_watch_busy", False):
            return
        spectating = getattr(self, "_spectate_session", None) is not None
        if spectating:
            # 観戦中は観戦を終えてから対局監視を始める（spectate spec §5.3）。終了はこのあと投げる board-watch-start
            # より先にメッセージループで処理される（観戦の監視・帯のバナーで下の「停止／消すだけ」に落とさない）
            self("spectate-stop")
        # 自動停止のお知らせ（STATUS_IDLE）は下の「バナーだけ消す」に落とさず、そのまま再開する
        # （お知らせが「ホットキーで再開」と案内している＝watch_toggle_action）
        # 「監視を開始」ボタンは、前回の警告が残っていても消すだけで終わらせず開始する
        if want != "start" and not spectating and watch_toggle_action(watcher is not None, self.board_watch_status) != "start":
            # watcher が None でも banner が残っていることがある（認識失敗・AI判定不成立・
            # SGF解析失敗の3経路は watcher を作らず warn を出して return するため、次のトグルは
            # ここではなく START 分岐に落ちてバナーが一生消えなかった＝Finding A）。
            # banner の有無を停止条件に含めることで、その場合も1押しでクリアできる
            # （停止時競合が残した緑バナーも同じ経路で拾える）
            if watcher is not None:
                # 片付け（輪・カーソル・先読みフラグ・走っている先読み）は _stop_board_watcher に任せる。
                # 以前はここで自前に片付けて board_watch_active を戻し忘れ、監視を止めた後の普通の対局でも
                # 難解のヨセの Probe 省略と自ノード解析の後回しが効き続けていた
                self._stop_board_watcher()
                self.log("board_watch: 監視を停止しました", OUTPUT_INFO)
            self._board_watch_status("", "")
            return
        self._board_watch_busy = True
        try:
            self.compact_guard_capture()
            settings = self._config.get("board_watch") or {}
            tsumego = self._config.get("tsumego_capture") or {}
            title = settings.get("window_title") or tsumego.get("window_title", "BlueStacks")
            sizes = [int(s) for s in (tsumego.get("board_sizes") or [9, 13, 19])]
            reader = AppBoardReader(title, sizes)
            try:
                grid = reader.read()
            except Exception as e:
                # 対局が始まる前に押した場合。盤が出るまで待って自動で始める（spec 追記19）
                def make_reader():
                    self.compact_guard_capture()
                    return AppBoardReader(title, sizes)

                self("board-watch-wait", make_reader, str(e))
                return
            # 手前の対局者（＝KaTrain の AI が打つ側）の色を対局者アイコンから読む（spec 追記10）。
            # 読めなければ None＝従来どおり KaTrain のプレイヤー設定のまま
            near, far = reader.player_icon_colors()
            self.log(f"board_watch: 対局者アイコン 手前={near or '?'} 相手={far or '?'}", OUTPUT_INFO)
            self("board-watch-start", reader, grid, reader.size, confirmed_near_color(near, far))
        finally:
            self._board_watch_busy = False

    # --- 観戦モード（spec 2026-11-15-spectate-watch-design.md §4・§5.3・§5.4） ---
    # セッションは self._spectate_session（dict）に持つ。監視スレッド（SpectateWatcher）は既存の監視と同じく
    # _board_watcher（kind="spectate"）に置き、自動反映 OFF の間も止めた監視をセッションに残す（「今すぐ反映」の
    # step_once に使う）。判断は board_spectate の純関数に置き、ここは配線だけにする。
    # セッションの鍵: reader / size / tip（本譜の末尾ノード）/ base_move_number（取り込み時のアプリの手数・読めなければ
    # None）/ agehama_base（取り込み時点のアゲハマ (黒が取った数, 白が取った数)）/ saved_players / line（tip までの
    # 再生のキャッシュ）/ notice（バナーにセッション自身のお知らせが出ている）/ auto / syncing / watcher

    def _spectate_trigger(self):
        """観戦モードのホットキー（既定 ctrl+alt+w）のワーカースレッド。観戦中なら終了、そうでなければ盤と対局情報を
        読んで開始する（文字認識は 1〜2 秒かかるのでこのスレッドで済ませ、反映はメッセージループに投げる）"""
        from katrain.core.board_spectate import read_spectate_info
        from katrain.core.board_watch import AppBoardReader

        now = time.time()
        if now - getattr(self, "_spectate_last_trigger", 0.0) < 2.0:
            return
        self._spectate_last_trigger = now
        if getattr(self, "_spectate_session", None) is not None:
            self("spectate-stop")
            return
        if getattr(self, "_board_watch_busy", False):
            return  # 対局監視・観戦の開始（盤の読み取り）が走っている
        self._board_watch_busy = True
        try:
            self.compact_guard_capture()
            settings = self._config.get("board_watch") or {}
            tsumego = self._config.get("tsumego_capture") or {}
            title = settings.get("window_title") or tsumego.get("window_title", "BlueStacks")
            sizes = [int(s) for s in (tsumego.get("board_sizes") or [9, 13, 19])]
            reader = AppBoardReader(title, sizes)
            try:
                grid = reader.read()
            except Exception as e:
                self.log(f"spectate: 盤面を認識できないため観戦を開始しません: {e}", OUTPUT_ERROR)
                self._board_watch_status(BW_STATUS_WARN, f"盤面を認識できません: {e}")
                return
            info = read_spectate_info(reader)
            self.log(f"spectate: 対局情報 {info}", OUTPUT_INFO)
            self("spectate-start", reader, grid, reader.size, info)
        finally:
            self._board_watch_busy = False

    def _do_spectate_start(self, reader, grid, size, info):
        """観戦の開始。動いている監視を止め、両者を人間にして局面を取り込み、監視を起動する。

        取り込みと監視の起動を 1 メッセージで済ませる（new-game で game_id が変わると後続のメッセージは捨てられる）。
        読めなかった項目は game/komi・game/rules・0・石数から仮置きし、どれか（ルール・コミ・アゲハマ・手番）が
        読めなければ入力欄を開く
        """
        from katrain.core.board_spectate import SpectateInfo, fallback_next_player

        self._spectate_end()  # 二重開始なら前の観戦を終えて（対局者設定を戻して）から
        if self._stop_board_watcher():
            self.log("spectate: 実行中の監視を停止してから観戦を始めます", OUTPUT_INFO)
        info = info or SpectateInfo()
        saved = {bw: (p.player_type, p.player_subtype) for bw, p in self.players_info.items()}
        for bw in "BW":
            # 観戦中は AI を一切打たせない（両者を人間にする。終了時に saved へ戻す）
            self.update_player(bw, player_type=PLAYER_HUMAN, player_subtype=PLAYING_NORMAL)
        rules = info.rules or self.config("game/rules", "japanese")
        komi = info.komi if info.komi is not None else self.config("game/komi", 6.5)
        agehama = (info.agehama_b or 0, info.agehama_w or 0)
        next_player = info.next_player or fallback_next_player(grid)
        session = {
            "reader": reader,
            "size": size,
            "tip": None,
            "base_move_number": info.app_move_number,
            "agehama_base": agehama,
            "saved_players": saved,
            "line": None,
            "notice": False,
            "auto": True,
            "syncing": False,
            "watcher": None,
        }
        if not self._spectate_import(session, grid, rules, komi, next_player, agehama, info.app_move_number):
            # 取り込めなかった（警告は _spectate_import が出した）＝観戦は始めない。対局者設定を開始前に戻す
            for bw, (player_type, player_subtype) in saved.items():
                self.update_player(bw, player_type=player_type, player_subtype=player_subtype)
            return
        self._spectate_session = session
        self._spectate_start_watcher(session)
        # 詰碁ビュー（右パネルを隠す）のままだと形勢グラフ・候補手の欄が見えない
        self._spectate_props(spectate_active=True, spectate_auto=True, tsumego_view=False)
        self._board_watch_status("", "")
        self._spectate_refresh_text(session)
        self.log(
            f"spectate: 観戦を開始しました（{size}路・手番={next_player}・{rules}・コミ{komi}・"
            f"アゲハマ 黒{agehama[0]} 白{agehama[1]}・アプリの手数={info.app_move_number}）",
            OUTPUT_INFO,
        )
        if None in (info.rules, info.komi, info.agehama_b, info.agehama_w, info.next_player):
            self._spectate_open_info_popup()

    def _spectate_import(self, session, grid, rules, komi, next_player, agehama, base_move_number):
        """観戦の取り込み（開始・取り込み直し・手番の訂正で共通）。成功したら True。

        コミ補正（engine_komi_offset）を付けた root を作ってから新規対局にする: Game の生成と同時に root の解析が
        走る（Game.__init__ の analyze_all_nodes）ので、後から付けると最初の解析が補正なしになる。
        agehama は取り込み時点の (黒が取った数, 白が取った数)。セッション（tip・アゲハマ・アプリの手数）は取り込めた
        ときだけ書き換える＝失敗しても前の状態のまま。失敗は ParseError に限らない: 石を取るアニメーションの途中を
        撮ると呼吸点の無い石が残った盤になり、Game の生成が例外になる（BaseGame._calculate_groups の
        "Unexpected illegal move"）
        """
        from katrain.core.board_spectate import capture_base_for, spectate_root

        agehama_b, agehama_w = agehama
        root = None
        self._spectate_importing = True  # _do_new_game の「観戦を終える」フックを外す
        try:
            root = spectate_root(grid, komi, rules, next_player, agehama_b, agehama_w)
            self._do_new_game(move_tree=root)  # move_tree ありの新規対局は解析モードに入る
        except Exception as e:
            if root is None or self.game.root is not root:
                self.log(f"spectate: 局面を取り込めません: {e}", OUTPUT_ERROR)
                self._spectate_banner(session, BW_STATUS_WARN, f"局面を取り込めません: {e}")
                return False
            # 新しい対局はできている（その後の画面まわりで失敗した）＝取り込みとしては成立している
            self.log(f"spectate: 取り込みの後始末でエラーが発生しました: {e}", OUTPUT_ERROR)
        finally:
            self._spectate_importing = False
        self.game.capture_base = capture_base_for(agehama_b, agehama_w)
        session["agehama_base"] = (agehama_b, agehama_w)
        session["base_move_number"] = base_move_number
        session["tip"] = root
        session["line"] = None
        # 観戦中は両者とも人間。回答帳の記録モードのまま始めると、取り込みの新規対局（_do_new_game）が記録を放棄して
        # 黒を記録前の対局者（AI）に戻すので、取り込むたびに揃え直す
        for bw in "BW":
            self.update_player(bw, player_type=PLAYER_HUMAN, player_subtype=PLAYING_NORMAL)
        return True

    def _spectate_start_watcher(self, session):
        watcher = self._spectate_new_watcher(session)
        session["watcher"] = watcher
        self._board_watcher = watcher
        self._board_watch_kind = "spectate"
        watcher.start()

    def _spectate_new_watcher(self, session):
        """SpectateWatcher を作る（起動はしない）。コールバックは監視スレッドで呼ばれるので、メッセージを投げるだけにする"""
        from katrain.core.board_spectate import SpectateWatcher, read_spectate_info, spectate_watch_settings

        reader = session["reader"]
        stash = {}  # get_state_fn が読んだ tip。同じ周の on_moves / on_reimport が持たせて投げる（すれ違いの検出用）

        def on_moves(moves, tip_depth, estimated):
            self("spectate-append", moves, tip_depth, estimated, tip=stash.get("tip"))

        def on_reimport(grid, reason):
            info = read_spectate_info(reader)  # 野狐は文字認識（1〜2 秒）。メッセージループ・GUI スレッドを塞がない
            self("spectate-reimport", grid, reason, info, tip=stash.get("tip"))

        return SpectateWatcher(
            capture_fn=self.overlay_open(reader),  # 読んだ盤を重ね描きにも渡す（撮影は増えない）
            get_state_fn=lambda: self.overlay_spectate_state(session, stash),
            on_moves=on_moves,
            on_reimport=on_reimport,
            on_status=lambda kind, text: self._spectate_watch_status(session, kind, text),
            settings=spectate_watch_settings(self._config.get("board_watch")),
            hints_fn=lambda: self._spectate_hints(reader),
        )

    def _spectate_state(self, session, stash):
        """監視スレッドが読む観戦のスナップショット。比較の基準は本譜の末尾（tip）までの再生で、表示中の局面
        （game.stones）は使わない＝ユーザーが過去の手を検討していても判定は変わらない"""
        from katrain.core.board_spectate import SpectateState

        if getattr(self, "_spectate_session", None) is not session or getattr(self, "_spectate_importing", False):
            return None
        game = self.game
        tip = session["tip"]  # 1 回だけ束縛する（取り込み直し・追記とすれ違っても同じ tip から読む）
        if game is None or tip is None or tip.root is not game.root:
            return None  # 取り込み直しの途中
        if game.insert_mode:
            # 挿入モード中は表示位置を動かせない（追記できない）。判定を保留し、抜けたら通常どおり確定・発火させる
            return None
        line = self._spectate_line(session, tip)
        if line is None:
            return None
        grids, _captured = line
        stash["tip"] = tip
        base = session["base_move_number"]
        return SpectateState(
            tip_grid=grids[-1],
            to_play=tip.next_player,
            tip_move_number=None if base is None else base + tip.depth,
            tip_depth=tip.depth,
            board_size=session["size"],
            ancestor_grids=tuple(grids[:-1]),
        )

    def _spectate_line(self, session, tip):
        """root の配置＋root→tip の再生（盤の列, 取り込み後に取られた石）。tip が同じ間はキャッシュを返す（監視は毎周呼ぶ）"""
        from katrain.core.board_spectate import spectate_line

        cached = session.get("line")
        if cached is not None and cached[0] is tip:
            return cached[1]
        line = spectate_line(tip.root, tip)
        session["line"] = (tip, line)
        return line

    def _spectate_hints(self, reader):
        """SpectateWatcher の hints_fn: (直前手の色, 野狐の窓タイトルの手数)。監視スレッドから read() の直後に呼ばれる"""
        from katrain.core.board_spectate import parse_fox_title
        from katrain.core.board_watch import BOARD_PROFILES

        number = None
        profile = BOARD_PROFILES.get(reader.profile_name())
        if profile is not None and profile.reads_info:
            title = reader.window_title_text()
            if title:
                number = parse_fox_title(title)[0]
        return reader.last_mover_color(), number

    def _spectate_watch_status(self, session, kind, text):
        """SpectateWatcher の on_status。観戦中であることは帯が示すので、手順どおり（in_sync）の表示はバナーに出さない。
        監視が出した警告・過去局面の表示だけを消し、セッション自身のお知らせ（取り込み直し・順序の推定）は残す"""
        from katrain.core.board_watch import STATUS_WATCHING, WATCHING_TEXT

        if getattr(self, "_spectate_session", None) is not session:
            return
        if kind == STATUS_WATCHING and text == WATCHING_TEXT:
            if not session.get("notice"):
                self._board_watch_status("", "")
            return
        session["notice"] = False
        self._board_watch_status(kind, text)

    def _spectate_banner(self, session, kind, text):
        """セッション自身のお知らせをバナーに出す（次の監視の in_sync では消えない＝_spectate_watch_status）"""
        session["notice"] = True
        self._board_watch_status(kind, text)

    def _spectate_props(self, **values):
        """観戦の Kivy プロパティを Kivy スレッドで更新する（ハンドラはメッセージループのスレッドで動く）"""

        def _set(_dt):
            for name, value in values.items():
                setattr(self, name, value)

        Clock.schedule_once(_set, 0)

    def _spectate_retry(self, session):
        """追記できなかった確定済みの手を、監視にもう一度確定・発火させる（自動反映 OFF なら次の「今すぐ反映」で）"""
        watcher = session.get("watcher")
        if watcher is not None:
            watcher.forget_fired()

    def spectate_end_for_new_game(self, player_setup):
        """新規対局ポップアップ（新規対局・局面の設定）が対局者の欄を読む直前に呼ばれる（popups.NewGamePopup.update_config）。

        観戦中なら観戦を終え、ユーザーがポップアップで触っていない色の欄を観戦前の対局者設定に書き直す。欄の同期
        （PlayerSetupBlock.update_player_info）は Clock で次のフレームに回るので、書き直さないと直後の
        update_playerinfo が観戦中の「人間・人間」を読み戻し、_do_new_game のフックが戻した設定を上書きする。
        Kivy スレッドから呼ばれる。観戦していなければ何もしない
        """
        from katrain.core.board_spectate import popup_players_after_spectate

        session = getattr(self, "_spectate_session", None)
        if session is None:
            return
        widgets = {}
        for bw, setup in player_setup.players.items():
            dump = setup.player_type_dump
            widgets[bw] = (dump["player_type"], dump["player_subtype"])
        current = {bw: (info.player_type, info.player_subtype) for bw, info in self.players_info.items()}
        chosen = popup_players_after_spectate(widgets, current, session["saved_players"])
        self._spectate_end()
        for bw, (player_type, player_subtype) in chosen.items():
            if widgets[bw] != (player_type, player_subtype):
                player_setup.update_player_params(bw, {"player_type": player_type, "player_subtype": player_subtype})

    def _spectate_counted(self, session):
        """取り込み後に KaTrain が数えた取り石（本譜の末尾まで・キーは取られた石の色）"""
        line = self._spectate_line(session, session["tip"])
        return dict(line[1]) if line is not None else {"B": 0, "W": 0}

    def _spectate_refresh_text(self, session):
        from katrain.core.board_spectate import agehama_totals, spectate_rules, spectate_status_text

        tip = session["tip"]
        root = tip.root
        agehama_b, agehama_w = agehama_totals(*session["agehama_base"], self._spectate_counted(session))
        text = spectate_status_text(
            tip.depth, session["base_move_number"], spectate_rules(root.ruleset), root.komi, agehama_b, agehama_w
        )
        self._spectate_props(spectate_text=text)

    def _spectate_open_info_popup(self):
        """対局情報の入力欄を開く（読めなかった項目があるとき）"""
        self("spectate-info-popup")

    def spectate_info_values(self):
        """対局情報の入力欄の初期値 {rules, komi, agehama_b, agehama_w, next_player}。

        アゲハマは「取り込み時点の分＋取り込み後に KaTrain が数えた分」＝アプリに出ている累計（欄にはアプリの数を
        そのまま入れられる）。手番は本譜の末尾の手番
        """
        from katrain.core.board_spectate import agehama_totals, spectate_rules

        session = getattr(self, "_spectate_session", None)
        if session is None or session.get("tip") is None:
            return {
                "rules": self.config("game/rules", "japanese"),
                "komi": self.config("game/komi", 6.5),
                "agehama_b": 0,
                "agehama_w": 0,
                "next_player": "B",
            }
        tip = session["tip"]
        root = tip.root
        rules = spectate_rules(root.ruleset)
        agehama_b, agehama_w = agehama_totals(*session["agehama_base"], self._spectate_counted(session))
        return {
            "rules": rules if isinstance(rules, str) else root.ruleset,
            "komi": root.komi,
            "agehama_b": agehama_b,
            "agehama_w": agehama_w,
            "next_player": tip.next_player,
        }

    def _do_spectate_append(self, moves, tip_depth, estimated, tip=None):
        """監視スレッドが確定したアプリ側の着手を本譜の末尾へ足す。表示は末尾を見ているときだけ進める（過去の手を
        検討中なら表示位置は動かさない）。末尾の手数が期待と違えば捨てる（既存の注入と同じ再検証）"""
        from katrain.core.board_spectate import ESTIMATED_NOTE, append_plan, node_in_tree, promote_to_main_line
        from katrain.core.board_watch import STATUS_WATCHING, grid_to_move

        session = getattr(self, "_spectate_session", None)
        if session is None:
            return
        game = self.game
        current_tip = session["tip"]
        if (tip is not None and tip is not current_tip) or current_tip.depth != tip_depth:
            self.log(
                f"spectate: 追記を破棄しました（末尾の手数 {current_tip.depth}!={tip_depth} か、取り込み直しとすれ違い）",
                OUTPUT_INFO,
            )
            return
        cursor = game.current_node
        plan = append_plan(
            cursor_is_tip=cursor is current_tip,
            tip_in_tree=node_in_tree(current_tip, game.root),
            insert_mode=game.insert_mode,
        )
        if plan == "skip":
            # 安全網（挿入モード中は _spectate_state が None を返すので、ふつうはここに来ない）。挿入モードの直前に
            # 確定した手。発火済みを忘れさせて、挿入モードを抜けたら同じ手をもう一度確定させる
            self.log(f"spectate: 挿入モード中のため {len(moves)} 手の追記を見送りました", OUTPUT_INFO)
            self._spectate_retry(session)
            return
        if plan == "reimport":
            self._spectate_reimport_after_moves(session, current_tip, moves, "本譜の末尾が削除されたため")
            return
        size = session["size"]
        first = None
        node = current_tip
        played = []
        appended = []  # game.play が返したノード（同じ手の子があれば使い回される＝新しいとは限らない）
        try:
            game.set_current_node(current_tip)
            for i, j, color in moves:
                move = Move(grid_to_move(i, j, size), player=color)
                # expected_node: 着手の間に棋譜ツリーのクリック（Kivy スレッド）が表示位置を動かしたら打たない（None）
                child = game.play(move, expected_node=node)
                if child is None:
                    break
                node = child
                first = first or child
                played.append(move.gtp())
                appended.append(child)
        except IllegalMoveException as e:
            # 途中まで足した手は末尾にしない（session["tip"] は動かしていない）。こちらが動かした表示位置は戻してから
            # 取り込み直しへ（取り込み直しが失敗しても、ユーザーは元の局面・セッションは元の末尾のまま）
            if game.current_node is node:
                game.set_current_node(cursor)
            self.log(f"spectate: 着手 {played} の次が非合法と判定されたため取り込み直します: {e}", OUTPUT_INFO)
            self._spectate_reimport_after_moves(session, current_tip, moves, f"着手が非合法と判定されたため（{e}）")
            return
        if len(played) < len(moves):
            # 表示位置がユーザーの操作で動いた。末尾は進めず、表示位置もユーザーのまま（足せた途中の手は末尾の下の枝に
            # 残り、もう一度足すときは SGFNode.play が同じ子を使う）。監視には同じ手をもう一度確定させる
            self.log(f"spectate: 追記の途中で表示位置が動いたため {played} で止めて再試行します", OUTPUT_INFO)
            self._spectate_retry(session)
            return
        session["tip"] = node
        # 本物の手を本筋（children[0]）にする。末尾でユーザーが候補を検討していると game.play は子を末尾に足すので、
        # そのままでは本筋・「次へ」・保存した棋譜がユーザーの変化をたどる（変化は 2 番目以降の枝として残す）
        with game._lock:
            promoted = promote_to_main_line(appended)
        if plan == "append_keep_cursor":
            if game.current_node is node:
                game.set_current_node(cursor)
        if plan == "append_keep_cursor" or promoted:
            # 表示位置が変わらないと棋譜ツリーは描き直されない（current_node の変化にだけ bind している）。
            # 枝の並べ替えも同じ
            Clock.schedule_once(lambda _dt: self.controls.move_tree.redraw(), 0)
        if estimated and first is not None:
            note = ESTIMATED_NOTE.format(n=len(moves))
            first.note = note
            self._spectate_banner(session, STATUS_WATCHING, note)
        elif session.get("notice"):
            session["notice"] = False  # 前のお知らせ（取り込み直し等）は手順どおりの着手が来たら下ろす
            self._board_watch_status("", "")
        self._spectate_refresh_text(session)
        self.log(f"spectate: {' '.join(played)} を反映しました（{plan}・推定={estimated}）", OUTPUT_INFO)
        self.update_state(redraw_board=True)

    def _do_spectate_reimport(self, grid, reason, info, tip=None):
        """監視スレッドが手順で説明できないと確定した観測盤を取り込み直す（対局者設定は触らない）。

        ルール・コミは今の root のまま。野狐は監視スレッドが読み直した info のアゲハマ・手番を使い、読めない盤では
        直前の累計と「末尾から交互に続いた」手番を仮定して確認を促す
        """
        from katrain.core.board_spectate import SpectateInfo, agehama_totals, assumed_next_player

        session = getattr(self, "_spectate_session", None)
        if session is None:
            return
        current_tip = session["tip"]
        if tip is not None and tip is not current_tip:
            self.log("spectate: 取り込み直しを破棄しました（追記・取り込み直しとすれ違い）", OUTPUT_INFO)
            return
        line = self._spectate_line(session, current_tip)
        tip_grid = line[0][-1] if line is not None else None
        if tip_grid == grid:
            return  # 先に積まれた追記で既に一致している
        info = info or SpectateInfo()
        checks = []
        if info.agehama_b is not None and info.agehama_w is not None:
            agehama = (info.agehama_b, info.agehama_w)
        else:
            agehama = agehama_totals(*session["agehama_base"], line[1] if line is not None else {})
            checks.append("アゲハマ")
        next_player = info.next_player
        if next_player is None:
            next_player = assumed_next_player(current_tip.next_player, tip_grid or grid, grid)
            checks.append("手番")
        self._spectate_reimport(session, grid, next_player, agehama, info.app_move_number, reason, checks)

    def _spectate_reimport_after_moves(self, session, tip, moves, why):
        """確定した着手を本譜に足せなかった（末尾が削除された・非合法と判定された）ので、着手後の盤を取り込み直す。
        アゲハマと手番は手順から正確に分かる（盤の再生で数える）"""
        from katrain.core.board_spectate import agehama_totals, replay_counting

        line = self._spectate_line(session, tip)
        replayed = replay_counting(line[0][-1], moves) if line is not None else None
        if replayed is None:
            self._spectate_banner(session, BW_STATUS_WARN, "着手を反映できませんでした（観戦をいったん終えて開始し直してください）")
            return
        grid, new_captured = replayed
        counted = {color: line[1][color] + new_captured[color] for color in ("B", "W")}
        agehama = agehama_totals(*session["agehama_base"], counted)
        base = session["base_move_number"]
        number = None if base is None else base + tip.depth + len(moves)
        next_player = "W" if moves[-1][2] == "B" else "B"
        self._spectate_reimport(session, grid, next_player, agehama, number, why, [])

    def _spectate_reimport(self, session, grid, next_player, agehama, base_move_number, reason, checks):
        root = self.game.root
        rules = root.get_property("RU", self.config("game/rules", "japanese"))
        komi = root.komi
        if not self._spectate_import(session, grid, rules, komi, next_player, tuple(agehama), base_move_number):
            # 取り込めなかった＝セッション（末尾・アゲハマ・アプリの手数）は前のまま。警告は _spectate_import が出した
            return
        text = "手順を追えなかったため局面を取り込み直しました"
        if checks:
            text += "（" + "・".join(checks) + "を確認してください）"
        self._spectate_banner(session, BW_STATUS_WARN, text)
        self._spectate_refresh_text(session)
        self.log(
            f"spectate: 局面を取り込み直しました（{reason}・手番={next_player}・アゲハマ 黒{agehama[0]} 白{agehama[1]}・"
            f"アプリの手数={base_move_number}・要確認={checks}）",
            OUTPUT_INFO,
        )

    def _do_spectate_info(self, rules, komi, agehama_b, agehama_w, next_player):
        """対局情報の入力欄の反映。ルール・コミは root（RU・KM）に書き、アゲハマは入力値（アプリに出ている累計）から
        取り込み後に数えた分を引いて「取り込み時点の分」に直して持つ（途中で開いて今の数を入れても二重に数えない）。
        手番は手順が無いときだけ取り込み直して変える。エンジンに渡すものが変わったら解析をやり直す"""
        from katrain.core.board_spectate import agehama_base, capture_base_for, engine_komi_offset, spectate_rules

        session = getattr(self, "_spectate_session", None)
        if session is None:
            return
        game = self.game
        root = game.root
        tip = session["tip"]
        counted = self._spectate_counted(session)
        totals_b, totals_w = (agehama_b, agehama_w)
        rules = rules or root.ruleset
        komi = float(komi) if komi is not None else root.komi
        old_b, old_w = session["agehama_base"]
        base = (
            agehama_base(int(totals_b), counted["W"]) if totals_b is not None else old_b,
            agehama_base(int(totals_w), counted["B"]) if totals_w is not None else old_w,
        )
        if next_player in ("B", "W") and next_player != tip.next_player:
            line = self._spectate_line(session, tip)
            if tip is root and line is not None:
                number = session["base_move_number"]
                if self._spectate_import(session, line[0][0], rules, komi, next_player, base, number):
                    self._spectate_refresh_text(session)
                    self.log(f"spectate: 手番を {next_player} にして取り込み直しました", OUTPUT_INFO)
                return
            self.log("spectate: 取り込み後の手順があるため手番の変更は反映しません", OUTPUT_INFO)
        before = (spectate_rules(root.ruleset), root.komi, root.engine_komi_offset)
        root.set_property("RU", rules)
        root.set_property("KM", komi)
        root.engine_komi_offset = engine_komi_offset(spectate_rules(rules), *base)
        session["agehama_base"] = base
        game.capture_base = capture_base_for(*base)
        if (spectate_rules(root.ruleset), root.komi, root.engine_komi_offset) != before:
            # ルールかエンジンに渡すコミが変わった＝解析をやり直す。走っている古いコミのクエリは先に捨てる
            # （set_analysis は世代を見ないので、遅れて届いた結果が消したばかりの解析に混ざる。対局の編集
            # ポップアップの再解析〈popups.NewGamePopup.update_config〉と同じ順）
            self.engine.on_new_game()
            game.analyze_all_nodes(even_if_present=True)
        self._spectate_refresh_text(session)
        self.log(
            f"spectate: 対局情報を反映しました（{rules}・コミ{komi}・取り込み時点のアゲハマ 黒{base[0]} 白{base[1]}・"
            f"エンジンへのコミ補正 {root.engine_komi_offset:+g}）",
            OUTPUT_INFO,
        )

    def _do_spectate_toggle_auto(self):
        """自動反映の ON/OFF。OFF は監視スレッドを止めるだけ（セッションは残す）、ON は同じ reader で監視を作り直す"""
        session = getattr(self, "_spectate_session", None)
        if session is None:
            return
        if session["auto"]:
            session["auto"] = False
            watcher = session.get("watcher")
            if watcher is not None:
                watcher.stop()  # 止めた監視はセッションに残す（「今すぐ反映」が step_once に使う）
            self.overlay_close()  # 周回が止まると盤の変化に追従できない＝古い印を残さない（ON で作り直す）
            if not session.get("notice"):
                self._board_watch_status("", "")  # 止めた監視の表示（過去局面など）を残さない
            self._spectate_props(spectate_auto=False)
            self.log("spectate: 自動反映を OFF にしました", OUTPUT_INFO)
            return
        session["auto"] = True
        self._spectate_start_watcher(session)
        self._spectate_props(spectate_auto=True)
        self.log("spectate: 自動反映を ON にしました", OUTPUT_INFO)

    def _do_spectate_sync_now(self):
        """「今すぐ反映」: 自動反映 OFF の間に 1 回だけ読み取り、同じ判定・同じ反映経路に流す（確定待ちはしない）。
        撮影・文字認識はワーカースレッドで行う。自動反映 ON の間は何もしない"""
        from katrain.core.board_spectate import BEHIND_TEXT
        from katrain.core.board_watch import STATUS_WATCHING, WATCHING_TEXT

        session = getattr(self, "_spectate_session", None)
        if session is None or session["auto"] or session.get("syncing"):
            return
        watcher = session.get("watcher")
        if watcher is None:
            return
        session["syncing"] = True

        def work():
            try:
                verdict = watcher.step_once()
            except Exception as e:
                self.log(f"spectate: 今すぐ反映でエラーが発生しました: {e}", OUTPUT_ERROR)
                verdict = None
            finally:
                session["syncing"] = False
            if verdict is None:
                self._spectate_watch_status(session, BW_STATUS_WARN, "アプリの盤面を読み取れませんでした（今すぐ反映）")
            elif verdict.kind == "in_sync":
                self._spectate_watch_status(session, STATUS_WATCHING, WATCHING_TEXT)
                self.log("spectate: 今すぐ反映: 変化はありません", OUTPUT_INFO)
            elif verdict.kind == "behind":
                self._spectate_watch_status(session, STATUS_WATCHING, BEHIND_TEXT)

        threading.Thread(target=work, daemon=True).start()

    def _do_spectate_stop(self):
        """観戦の終了（帯の「終了」・ホットキーの再押下）。対局者設定を開始前に戻す。棋譜とコミ補正・取り石の下駄は
        その棋譜の属性なので残す"""
        if not self._spectate_end():
            self._spectate_props(spectate_active=False)

    def _spectate_end(self):
        """観戦を終える（終了・ホットキー・新規対局・他の監視の開始のどこからでも）。終えたら True。

        セッションを最初に外すので、_stop_board_watcher・_do_new_game から入り直しても 1 回だけ走る
        """
        session = getattr(self, "_spectate_session", None)
        if session is None:
            return False
        self._spectate_session = None
        watcher = session.get("watcher")
        if watcher is not None:
            watcher.stop()
            if getattr(self, "_board_watcher", None) is watcher:
                self._board_watcher = None
                self._board_watch_kind = None
            self.overlay_close()
        for bw, (player_type, player_subtype) in session["saved_players"].items():
            self.update_player(bw, player_type=player_type, player_subtype=player_subtype)
        self._spectate_props(spectate_active=False, spectate_auto=True, spectate_text="")
        self._board_watch_status("", "")
        self.log("spectate: 観戦を終了しました（対局者設定を開始前に戻しました）", OUTPUT_INFO)
        return True

    def _autoloop_trigger(self):
        """ctrl+alt+a のワーカースレッド。OFF なら ADB に接続して開始、ON なら停止する。

        本体は `_autoloop_lock` で直列化する（実機 2026-08-23: 起動は discover_serial の
        connect で数秒かかるので、その間に来た 2 回目のホットキーが `current is None` のまま
        2 本目のコントローラを作り、片方が孤児になって盤を壊した）。取れなければ何もしない。
        """
        if not self._autoloop_lock.acquire(blocking=False):
            self.log("autoloop: 起動/停止の処理中です", OUTPUT_INFO)
            return
        try:
            self._autoloop_trigger_locked()
        finally:
            self._autoloop_lock.release()

    def _autoloop_stop_all(self, current=None):
        """起動済みコントローラを全部止める（孤児が残っていても必ず止まる）"""
        targets = list(self._autoloop_instances)
        if current is not None and current not in targets:
            targets.append(current)
        for controller in targets:
            try:
                controller.stop()
            except Exception as e:
                self.log(f"autoloop: 停止に失敗しました: {e!r}", OUTPUT_INFO)
        self._autoloop_instances = []
        self._autoloop = None

    def _autoloop_trigger_locked(self):
        # discover_serial は _autoloop_find_serial 側で import する（探索の詳細はそちらに集約）
        from katrain.core.tsumego_autoloop import (
            AdbClient,
            AutoLoopController,
            Ledger,
            Vision,
            autoloop_settings_from_config,
        )

        now = time.time()
        if now - getattr(self, "_autoloop_last_trigger", 0.0) < 2.0:
            return
        self._autoloop_last_trigger = now
        current = getattr(self, "_autoloop", None)
        if current is not None and current.state == "IDLE":
            # ループが自分で止まった後（max_problems 到達・連続失敗）。スレッドは IDLE のまま
            # 回り続けるので `running` は真だが、ユーザーから見れば「止まっている」。
            # このキーは「もう一度回す」の意味なので、片付けてから開始側へ落とす
            self._autoloop_stop_all(current)
            self.log("autoloop: 停止状態のループを破棄して再開します", OUTPUT_INFO)
            current = None
        if current is not None:
            self._autoloop_stop_all(current)
            self.log("autoloop: 停止しました", OUTPUT_INFO)
            self._tsumego_message("自動ループを停止しました", kind="info")
            return
        # ここから先（設定読み込み〜discover〜connect〜構築〜start）は丸ごと try で包む。
        # 実測 2026-08-23: 設定が壊れている・BlueStacks が落ちている等の例外がホットキーの
        # ワーカースレッドで消え、ユーザーからは「押しても何も起きない」に見えていた
        self._tsumego_message("ADB に接続中…", kind="info")
        try:
            settings = autoloop_settings_from_config(self._config.get("tsumego_autoloop"))
            cap = self._config.get("tsumego_capture") or {}
            if not cap.get("auto_ai_black", True):
                # 黒が AI でないと KaTrain は正解手を打たない＝ループは毎問タイムアウトするだけ
                self._tsumego_message(
                    "詰碁キャプチャの auto_ai_black が OFF です（黒=AI にしてから開始してください）",
                    kind="warn",
                    seconds=8,
                )
                return
            serial = settings.adb_serial or self._autoloop_find_serial(settings)
            if not serial:
                self._tsumego_message(
                    "ADB デバイスが見つかりません（BlueStacks 設定で ADB を ON にして再起動）", kind="warn", seconds=8
                )
                return
            adb = AdbClient(settings.adb_path, serial)
            adb.connect()
            if not adb.is_device():
                raise RuntimeError(f"{serial} が device として見えません")
            pkg = adb.foreground_package()
            self.log(f"autoloop: ADB 接続先 {serial}（前面: {pkg or '不明'}）", OUTPUT_INFO)
            sizes = [int(s) for s in (cap.get("board_sizes") or [9, 13, 19])]
            controller = AutoLoopController(
                adb,
                Vision(sizes, ui_points=settings.ui_points),
                self._autoloop_callbacks(),
                settings,
                Ledger(settings.ledger_path),
            )
            self._autoloop = controller
            self._autoloop_instances.append(controller)
            controller.start()
            self._autoloop_serial = serial  # 次回はここから試す（探索の数秒を省く）
            self.log(f"autoloop: 開始しました（{serial}）", OUTPUT_INFO)
            self._tsumego_message(f"自動ループを開始しました（{serial}・ctrl+alt+a で停止）", kind="info")
        except Exception as e:
            self.log(f"autoloop: 開始できません: {e!r}", OUTPUT_ERROR)
            self._tsumego_message(f"自動ループを開始できません: {e}", kind="warn", seconds=8)

    def _autoloop_find_serial(self, settings):
        """前回つながった serial を先に試し、だめなら bluestacks.conf を探索する。

        前回の serial は「詰碁アプリが前面にあるか」（foreground_package）も確認する。複数の
        BlueStacks インスタンスを行き来していると、前回繋がった serial は生きていても別アプリが
        前面のことがあり、そのまま使うと誤ったインスタンスへ着手を打ち続けてしまう。前面が違えば
        探索（discover_serial の prefer_package）に回してアプリが前面のインスタンスを選び直す。

        探索は 1 本あたり 3 秒で切る（既定 10 秒だと応答しない port の数だけ GUI が固まる）
        """
        from katrain.core.tsumego_autoloop import APP_PACKAGE, AdbClient, discover_serial

        remembered = getattr(self, "_autoloop_serial", "")
        if remembered:
            try:
                probe = AdbClient(settings.adb_path, remembered, timeout_s=3.0)
                if probe.connect() and probe.is_device() and probe.foreground_package() == APP_PACKAGE:
                    return remembered
            except Exception as e:
                self.log(f"autoloop: 前回の serial {remembered} は使えません（{e}）", OUTPUT_INFO)
        return discover_serial(settings.adb_path, timeout_s=3.0)

    def _autoloop_callbacks(self):
        """コントローラが使う GUI 側の操作（どれもワーカースレッドから呼ばれる）"""
        from types import SimpleNamespace

        from katrain.core.board_watch import grid_to_move

        def trigger_capture():
            # 戻り値は「実際にキャプチャを起動したか」（False なら busy/debounce で何もしていない）
            return self._tsumego_capture_trigger(black_to_attack=None, frameless=False, force=True)

        def save_line(base_grid, moves_grid, protect_log=True):
            size = len(base_grid)
            moves = [(grid_to_move(i, j, size), color) for (i, j), color in moves_grid]
            return self._save_answer_line(base_grid, moves, protect_log=protect_log)

        def stop_watch():
            if self._stop_board_watcher(kinds=("tsumego",)):
                self._board_watch_status("", "")

        def record_correct(token):
            return self._record_correct_answer(token)

        def notify(kind, text):
            self._tsumego_message(text, kind=kind)

        def log(text):
            self.log(text, OUTPUT_INFO)

        return SimpleNamespace(
            trigger_capture=trigger_capture,
            save_line=save_line,
            stop_watch=stop_watch,
            record_correct=record_correct,
            notify=notify,
            log=log,
        )

    def _do_capture_fullboard_apply(self, grid):
        # Web サイトの全体表示（盤全体が写っている）キャプチャ: 詰碁パイプライン（枠・解析リージョン・
        # ai:tsumego・回答帳・ソルバ）を一切通さず、局面を通常の解析モードで読み込むだけ。
        # 全体表示の問題は「盤面把握して最善手手順を答える」タイプなので、通常解析の候補手表示が回答になる
        from katrain.core.tsumego_capture import CaptureError, grid_to_sgf

        komi = self.config("game/komi", 6.5)
        try:
            move_tree = KaTrainSGF.parse_sgf(grid_to_sgf(grid, komi=komi))
        except (ParseError, CaptureError) as e:
            self.log(f"盤面キャプチャSGF解析失敗: {e}", OUTPUT_ERROR)
            return
        self._do_new_game(move_tree=move_tree)  # move_tree ありの new-game は解析モードに入る
        self.log(f"tsumego_capture: 全体表示の盤面（{len(grid)}路）を通常解析モードで取り込みました", OUTPUT_INFO)
        # 直前が詰碁キャプチャだと B=AI(ai:tsumego) のままで、プレイモードに切り替えた瞬間に
        # AI が勝手に打ち出す。全体表示は読むだけの局面なので両者を人間に戻す
        self.update_player("B", player_type=PLAYER_HUMAN, player_subtype=PLAYING_NORMAL)
        self.update_player("W", player_type=PLAYER_HUMAN, player_subtype=PLAYING_NORMAL)
        self.controls.set_status("盤面を取り込みました（全体表示のため通常解析モード・黒番）", STATUS_INFO)

        def finish_gui(_dt):
            self.compact_exit()  # 小窓のままでは解析の画面が見えない
            try:
                user32 = ctypes.windll.user32
                hwnd = user32.FindWindowW(None, Window.title)
                if hwnd and user32.IsIconic(hwnd):
                    Window.restore()
                Window.raise_window()
            except Exception as e:
                self.log(f"tsumego_capture: ウィンドウ前面化失敗: {e}", OUTPUT_DEBUG)

        Clock.schedule_once(finish_gui, 0.1)

    def _do_tsumego_capture_apply(
        self, grid, ko, margin, black_to_attack=None, frameless=False, capture_note=None, view_kind="app"
    ):
        # メッセージループスレッドで実行。既定は枠あり（use_frame: false で枠なし運用も選択可能）。
        # 枠なしを既定にしなかった理由: 実機検証で二律背反が判明したため。空いた盤面を放置すると
        # 地合いが支配し詰碁を読む動機が消える（実測: ある局面で-53目/勝率0%、別の局面で+37目/勝率100%）。
        # コミで均衡させると今度はリージョン内の空点自体が最善手候補になり、正解手が埋もれる
        # （実測: 正解手が1800visits中わずか2visits）。枠は盤面を約80子書き換えるため死活自体を
        # 変えてしまう疑いも残り、これが枠なしモードをコードに残してある理由。
        # ただし枠が詰碁自体を壊している（手番側の石が開始時点で死）と判定されたキャプチャは、
        # 枠あり設定でもその回だけ枠なしに落ちる（_choose_tsumego_frame が None を返す）。
        # new-game と解析発行は同一メッセージ内で行う
        # （分割すると new-game で game_id が変わり後続メッセージが破棄されるため）
        from katrain.core import tsumego_answer_book as answer_book
        from katrain.core.tsumego_capture import CaptureError, capture_settings_for_frame_mode, grid_to_sgf

        settings = self._config.get("tsumego_capture") or {}
        # 枠なしキャプチャ（hotkey_noframe）はここで設定を差し替えるだけ。以降の分岐は
        # `use_frame: false` の既存経路そのものなので、押されていないキャプチャは不変
        settings = capture_settings_for_frame_mode(settings, frameless)
        komi = self.config("game/komi", 6.5)
        # 詰碁は1問1ファイルでログを取る（~/.katrain/logs/tsumego_<日付>_<時刻>.log。未保護は古い順に
        # 自動削除、回答帳に記録した保護ぶんは30日で logs/archive の月別 zip へ畳む）。
        # ここで開くのは、出題の判断（抽出・検算・枠の採否）が _do_new_game より前に出るため
        # ＝ここより後ろで開くと肝心の判断が直前の問題のファイルに落ちる
        self.start_game_log(kind="tsumego")
        try:  # 認識した盤面をログ先頭に残す（この1ファイルだけで局面を再現できるように）
            from katrain.core.tsumego_problem import grid_to_stones

            bl, wh, (sz, _) = grid_to_stones(grid)
            self.log(
                f"tsumego_capture: 認識盤面 {sz}路 komi={komi} ko={ko} margin={margin}"
                f" black_to_attack={black_to_attack}"
                + (
                    f" 枠なし指定=True（ホットキー。解析リージョンは region_pad={settings.get('region_pad')}）"
                    if frameless
                    else ""
                ),
                OUTPUT_INFO,
            )
            for label, pts in (("黒", bl), ("白", wh)):
                self.log(f"tsumego_capture: {label} {' '.join(sorted(Move(p).gtp() for p in pts))}", OUTPUT_INFO)
        except Exception as e:
            self.log(f"tsumego_capture: 認識盤面のログ出力に失敗（{e}）", OUTPUT_INFO)
        if capture_note:
            # Web 盤面認識（格子線＋座標ラベル）で来たキャプチャはその素性もログに残す
            # （部分表示は切れた辺の先の石が原理的に見えないので、誤答調査で最初に確認する）
            self.log(f"tsumego_capture: {capture_note}", OUTPUT_INFO)
        board, analysis_region = None, None
        # 回答帳（スペック 2026-08-02-tsumego-answer-book-design.md）は枠を張る**前**の認識石で照合する。
        # ここで引いておくのは、枠の採否（下）で「記録手順が枠の足した石に乗るか」を見るため（追記4）。
        # game への取り付けは _do_new_game の後（新しい game に付ける）
        book_key = book_transforms = book_entry = book_stones = None
        try:
            from katrain.core.tsumego_problem import grid_to_stones

            bk_black, bk_white, (bk_size, _) = grid_to_stones(grid)
            book_key, book_transforms = answer_book.canonicalize(bk_black, bk_white, bk_size, "B")
            book_stones = (bk_black, bk_white, bk_size)
            book_entry = answer_book.get_book(lambda msg: self.log(msg, OUTPUT_INFO)).lookup(book_key)
        except Exception as e:
            self.log(f"tsumego_capture: 回答帳の照合に失敗（{e}）", OUTPUT_INFO)
        # 死活ソルバモード（スペック 2026-08-01-tsumego-solver-design.md）: KataGo を使わず問題を
        # 静的に抽出できたら、枠を張らず盤面をそのまま出題する（§3。枠の採否判定 KataGo 最大5本が消える）。
        # 抽出できない盤は従来どおり枠張り経路へ（§9.2 フォールバック）
        solver_problem = None
        if settings.get("solver_enabled", True):
            started = time.time()
            try:
                from katrain.core.tsumego_problem import (
                    extract_problem,
                    solver_capture_within_gates,
                    DEFAULT_MAX_REGION_POINTS,
                )

                solver_problem = extract_problem(
                    grid=grid,
                    to_play="B",
                    max_region_points=int(settings.get("solver_max_region_points", DEFAULT_MAX_REGION_POINTS)),
                )
            except Exception as e:  # ProblemError 含む。抽出失敗は現行経路へ
                self.log(
                    f"tsumego_capture: ソルバ用の問題抽出に失敗（{e}）。現行経路で出題します", OUTPUT_INFO
                )
                solver_problem = None
            if solver_problem is not None:
                # ソルバで**速く**解ける規模のときだけソルバモードにする（P1 実測: 解けたのは
                # region<=23・空点<=12 で最大 11.1 秒、空点23以上は1800秒でも未達）。ゲートを
                # 実測封筒より広く（26/14）取っていたときは、マージン帯に入った問題の初手が
                # df-pn の求解をそのまま待たされた（実測 2026-08-02: region24/空点12 が
                # 29.0s native・着手決定 26.2 秒＝1問20秒の予算をこの1手で壊す。spec 追記4）。
                # 規模超過を枠なしで出題してからフォールバックすると従来の枠あり経路より
                # 弱くなるため、ここで従来経路（枠張り）に譲る＝挙動は完全に現行のまま（G5）。
                # 判定は共有ヘルパー（空点<=9 の拡張帯込み＝2026-08-15 実測。tsumego_problem 参照）
                gates_ok, gates_detail = solver_capture_within_gates(solver_problem, settings)
                if not gates_ok:
                    self.log(
                        f"tsumego_capture: {gates_detail} はソルバで解ける規模を超えるため、"
                        f"現行経路（枠張り）で出題します",
                        OUTPUT_INFO,
                    )
                    solver_problem = None
            if solver_problem is not None:
                # 出題前の検算（spec 追記10・case AD）: 詰碁は手番側に正解手がある問題なので、
                # 抽出した問題が FAILED（手番側は勝てない）と証明されたらその抽出は別物。
                # 出題してしまうと analysis_region が誤った小さい箱に固定され、戦略が FAILED で
                # フォールバックしても KataGo は箱の外の正解手を打てない＝ここでしか救えない。
                # 予算内に決まらなければ従来どおり出題する（solver_verdict_ms）
                from katrain.core import tsumego_solver_api as solver_api

                started = time.time()
                if solver_api.problem_is_hopeless(
                    solver_problem, settings, lambda msg, level=None: self.log(msg, OUTPUT_INFO)
                ):
                    self.log(
                        f"tsumego_capture: 抽出した問題は手番側が勝てない（FAILED）と裁定されました"
                        f"＝抽出が元の詰碁と別物です。現行経路（枠張り）で出題します"
                        f" [検算 {time.time() - started:.2f} 秒]",
                        OUTPUT_INFO,
                    )
                    solver_problem = None
            if solver_problem is not None:
                board = grid  # 盤面をそのまま出す（枠を張らない）
                # 解析リージョンは**抽出 region の外接矩形にしない**。ソルバは自前の
                # problem.region で解くのでこの矩形を必要としないが、KataGo 側（フォールバックの
                # ai:tsumego と、セッションの再抽出 hint = build_session_from_game の
                # region_of_interest）はこれに縛られる。抽出が戦いの一部しか覆えていなかった場合、
                # ソルバが FAILED でフォールバックしても KataGo は箱の外の正解手を打てない。
                # 実測 2026-08-05 case AF（13路左上・ログ tsumego_20260805_002009）: アタリの
                # 黒 {A11,A12,A13} は白ターゲットと石でしか接しておらず（黒の呼吸点は A10 だけ、
                # 白の呼吸点は C11/C12/C13 で共有ゼロ）閉包に一度も現れないため、抽出 region は
                # 18点＝A列が丸ごと外になった。白 A10 でその黒を取られると跡地が白の眼形＝急所で、
                # 正解は A12 なのに解析リージョン B9-F13 の外。generate_move_e2e 実測（同一局面・
                # 3run）: 抽出 bbox(25点)→**F10 3/3**（GUI の誤答そのもの・pointsLost +19.53）／
                # 枠なし経路と同じ region(63点)→**A12 3/3**。再抽出の hint も
                # `defend target=3子 region=25点`（A12 は外）→ `attack target=13子 region=63点`
                # （A12 を含む）に改善する。枠を張らない盤なのだから、リージョンも枠なし経路と
                # 同じ「石の密集部＋pad」であるべき（抽出の狭さを KataGo に伝播させない）
                _, analysis_region = self._tsumego_frameless_board(grid, settings, quiet=True)
                self.log(
                    f"tsumego_capture: ソルバモードで出題します type={solver_problem.problem_type.value}"
                    f" target={len(solver_problem.target)}子 region={len(solver_problem.region)}点"
                    f"（解析リージョンは枠なし経路と同じ{'全盤' if analysis_region is None else '範囲'}）"
                    f" [抽出 {time.time() - started:.2f} 秒]",
                    OUTPUT_INFO,
                )
        if board is None and settings.get("use_frame", False):
            started = time.time()
            chosen = self._choose_tsumego_frame(grid, komi, ko, margin, settings, black_to_attack_p=black_to_attack)
            # 枠の採否は解析を数本回すのでキャプチャの待ち時間に直接乗る。遅いと感じたときに
            # どこが効いているか分かるように必ず出す（読み直しは1本 3〜4 秒）
            self.log(f"tsumego_capture: 枠の採否判定に {time.time() - started:.1f} 秒", OUTPUT_INFO)
            if chosen is not None and book_entry is not None:
                # 回答帳 追記4: 記録手順（黒白どちらの手も）が枠の足した石に乗る問題は、枠なし
                # （hotkey_noframe と同じ設定＝use_frame False・region_pad=noframe_region_pad）で出題する。
                # 枠は「認識石の bbox+margin」の閉じた箱で、`fit_margin` が枠外に代償地帯を要るぶん
                # 大型問題では margin が縮み、壁が正解手順の通り道に乗る（case AG）。初見では
                # 判定できない（hotkey_noframe はそのための手動指定）が、回答帳に手順があるなら
                # 枠を張る前に分かる。実測 2026-11-07 回答帳キー 452e79c7de…: 白 17手目 B4 /
                # 19手目 A4 が黒の壁石で、黒が記録どおり 9 手打ったあと白の注入が
                # "Space occupied" で止まり誤答（2026-08-24 にも同一）。解析条件はこの問題だけ変わる
                collisions = answer_book.line_frame_collisions(
                    book_entry, book_transforms, book_stones[2], answer_book.frame_added_points(grid, chosen[0])
                )
                if collisions:
                    settings = capture_settings_for_frame_mode(settings, True)
                    hits = "・".join(f"{n + 1}手目 {'黒' if p == 'B' else '白'} {g}" for n, p, g in collisions)
                    self.log(
                        f"tsumego_capture: 回答帳の記録手順が枠の石と重なるため（{hits}）、この問題は枠なしで"
                        f"出題します（解析リージョンは region_pad={settings.get('region_pad')}）",
                        OUTPUT_INFO,
                    )
                    chosen = None
            if chosen is not None:
                board, analysis_region = chosen
        if board is None:  # 枠なし設定、または枠が詰碁を壊していると判定された場合
            board, analysis_region = self._tsumego_frameless_board(grid, settings)
        try:
            move_tree = KaTrainSGF.parse_sgf(grid_to_sgf(board, komi=komi))
        except ParseError as e:
            self.log(f"詰碁キャプチャSGF解析失敗: {e}", OUTPUT_ERROR)
            self._autoloop_capture_failed(f"詰碁キャプチャSGF解析失敗: {e}")
            return
        except CaptureError as e:
            # 石が1つも無い等、grid_to_sgf自体が弾くケース。self.log(OUTPUT_ERROR)は
            # 本クラスのlog()内でステータスバーにも転送されるため、_tsumego_capture_failed同様
            # ユーザーに認識できる（メッセージループスレッドなのでClock経由のGUI操作は不要）
            self.log(f"詰碁キャプチャ失敗: {e}", OUTPUT_ERROR)
            self._autoloop_capture_failed(f"詰碁キャプチャ失敗: {e}")
            return
        self._do_new_game(move_tree=move_tree, _log=False)  # ログは上で詰碁用に開いてある
        # ソルバモード: 抽出済みの問題コンテキストを新しいゲームに引き渡す（§9.1 照会プロトコル。
        # 戦略はこれを使ってセッションを作り、以後の手番で再抽出しない）
        self.game.tsumego_solver_problem = solver_problem
        # 白番自動反映（spec 2026-08-22）の比較基準。枠を張る**前**の認識グリッド＝アプリの盤
        # そのもの。tsumego_book_stones を流用しないのは、あちらが回答帳の照合 try の中で
        # 設定され、照合に失敗すると設定されないため（監視の基準を別機能の副産物にしない）
        self.game.tsumego_app_grid = grid
        # 回答帳（スペック 2026-08-02-tsumego-answer-book-design.md）: 枠を張る前の認識石で
        # 計算した正規化キーと照合結果（上）を新しい game に取り付ける。ヒットしたら戦略が
        # 記録手順を0秒で再生する。枠張り・ソルバゲートの判断は従来どおり（スペック§5）＝
        # 例外は記録手順が枠の石に乗る問題だけ枠なしに落とす（追記4・上の枠の採否の中）
        if book_key is not None:
            self.game.tsumego_book_key = book_key
            self.game.tsumego_book_transforms = book_transforms
            self.game.tsumego_book_stones = book_stones
            self.game.tsumego_book_entry = book_entry
            # キーはログと回答帳（~/.katrain/tsumego_answers.json）を join する唯一の手掛かり。
            # 保護したログから正解手順を引くために、ヒットの有無に関係なく必ず出す
            self.log(f"tsumego_capture: 回答帳キー {book_key}", OUTPUT_INFO)
            if book_entry is not None:
                self.log(
                    f"tsumego_capture: 回答帳にヒット（記録 {len(book_entry['lines'])} 手順）。"
                    f"黒は記録どおりに打ちます",
                    OUTPUT_INFO,
                )
            Clock.schedule_once(lambda _dt: setattr(self, "tsumego_book_ready", True), 0)
        if solver_problem is not None:
            # 投機実行（§8.3-7）: GUI 描画と並行して root を解き、証明ストアを温めておく。
            # 結果は捨ててもよい（着手時の solve がキャッシュ/温TTで速くなる）
            game_ref = self.game

            def _solver_presolve():
                from katrain.core import tsumego_solver_api as solver_api

                session = solver_api.build_session_from_game(
                    game_ref, settings, lambda msg, level=None: self.log(msg, OUTPUT_INFO)
                )
                if session is not None:

                    def _policy_hint():
                        # root スキャンの順序ヒント: クイック解析（300visits・実測 0.4〜1.0 秒で
                        # 到着）の候補を visits 降順で返す。まだ無ければ None（presolve が
                        # HINT_WAIT_S を上限に待つ）。順序ヒントは評価順だけを変え答えを変えない
                        # （ソルバ設計スペック追記5）
                        try:
                            node = game_ref.current_node
                            if node.analysis.get("root") is None:
                                return None
                            cands = sorted(node.candidate_moves, key=lambda c: -c.get("visits", 0))
                            pts = [
                                Move.from_gtp(c["move"]).coords
                                for c in cands
                                if c.get("move") and c["move"].lower() != "pass"
                            ]
                            return pts or None
                        except Exception:
                            return None

                    session.policy_hint_provider = _policy_hint
                    # 突き合わせの sticky 却下（`_solver_answer_rejected` が False を書く）を
                    # 上書きしないこと。この投機は別スレッドなので、初手で却下が起きた直後に
                    # ここが走ると sticky が解除されて次手からソルバが復活する
                    if getattr(game_ref, "tsumego_solver_session", None) is not None:
                        return
                    game_ref.tsumego_solver_session = session
                    session.presolve()

            threading.Thread(target=_solver_presolve, daemon=True).start()
        try:
            # 詰碁の正解手判定用に、初期解析＋以降の毎手のリージョン解析を深掘り専用クエリ
            # （visits指定・時間無制限）にする。0以下で既定解析にフォールバック
            deep_visits = int(settings.get("analysis_visits", 1800))
            self.game.region_analysis_visits = deep_visits if deep_visits > 0 else None
        except (TypeError, ValueError):
            self.game.region_analysis_visits = None
        try:
            # root の探索の広げ方。0 だと1手に集中して正解手が読まれないまま切り捨てられる
            self.game.region_analysis_wide_root_noise = float(
                settings.get("region_wide_root_noise", REGION_ANALYSIS_WIDE_ROOT_NOISE)
            )
        except (TypeError, ValueError):
            self.game.region_analysis_wide_root_noise = REGION_ANALYSIS_WIDE_ROOT_NOISE
        try:
            # 人間（白番）の考慮時間中に有力応手の子局面を先読みして NN キャッシュを温める本数。
            # 結果は捨てるだけ（着手判定への影響ゼロ）で、的中時は次の1800visits解析が数倍速くなる
            self.game.region_prefetch_replies = int(settings.get("ponder_replies", 3))
        except (TypeError, ValueError):
            self.game.region_prefetch_replies = 3
        self._apply_tsumego_region(analysis_region, board_size=len(grid))
        maximize = settings.get("maximize_on_capture", True)
        auto_ai = settings.get("auto_ai_black", True)
        if auto_ai:
            # 黒=AI（最善手=正解手）・白=人間。AI自動着手はプレイモードでのみ発火する。
            # モード切替は switch_ui_mode のトグルではなくプレイタブを直接トリガーする
            # （_do_new_game/_do_tsumego_frame が解析モード切替クリックをスケジュール済みで、
            #  トグルだと mode の読み値がクリック発火前になり競合する。Kivy Clock は同一timeoutの
            #  イベントをスケジュール順に発火するため、後からの直接指定で必ずプレイモードに収束）
            # 詰碁の正解判定は対象石群の死活で決まるため、盤全体の目数で選ぶ ai:default ではなく
            # ownership の変化量で選ぶ ai:tsumego を使う。ソルバモードで問題を抽出できたときは
            # 死活を厳密に解く ai:tsumego_solver（解けない盤は戦略内で ai:tsumego へフォールバック）
            tsumego_subtype = AI_TSUMEGO_SOLVER if solver_problem is not None else AI_TSUMEGO
            self.update_player("B", player_type=PLAYER_AI, player_subtype=tsumego_subtype)
            self.update_player("W", player_type=PLAYER_HUMAN, player_subtype=PLAYING_NORMAL)
            Clock.schedule_once(lambda _dt: self.play_mode.play.trigger_action(duration=0))
            self.controls.set_status("詰碁盤面を取り込みました（黒:AIが正解手を打ちます）", STATUS_INFO)
        else:
            self.controls.set_status("詰碁盤面を取り込みました", STATUS_INFO)

        def finish_gui(_dt):
            # kvバインディングがグラフィックス命令に触るため、プロパティ変更はメインスレッドで行う
            if auto_ai:
                self.controls.timer.paused = True  # プレイモードで白番考慮中の秒読みビープを防ぐ
                # 対局者ウィジェットの更新は Clock 経由で後から走り、選択肢に無い player_subtype は
                # ドロップダウンの現在値で上書きされることがある（実測 2026-07-30: 起動後1回目の
                # キャプチャだけ ai:default に戻り、詰碁戦略が丸ごと無効化されていた）。
                # ここは round-trip の後なので、実効値を検証して必要なら入れ直す
                if self.players_info["B"].player_subtype != tsumego_subtype:
                    self.log(
                        f"tsumego_capture: 黒番が {self.players_info['B'].player_subtype} に戻されたため "
                        f"{tsumego_subtype} を再設定します",
                        OUTPUT_INFO,
                    )
                    self.update_player("B", player_type=PLAYER_AI, player_subtype=tsumego_subtype)
            self.compact_exit()  # 詰碁は全体表示で解く（小窓なら戻す）
            if maximize:
                self.tsumego_view = True  # 盤面拡大（下部ナビは残る。F12/`で通常表示に復帰）
            try:
                user32 = ctypes.windll.user32
                hwnd = user32.FindWindowW(None, Window.title)
                if hwnd and user32.IsIconic(hwnd):
                    Window.restore()
                Window.raise_window()
            except Exception as e:
                self.log(f"tsumego_capture: ウィンドウ前面化失敗: {e}", OUTPUT_DEBUG)
            # 監視の開始は finish_gui の**末尾**で行う。対局者ウィジェットの Clock 経由の
            # 更新が player_subtype を ai:default へ巻き戻すことがあり、この関数がその実効値を
            # 検証して入れ直しているため（実測 2026-07-30）。入口ゲートは検証後の値で判定する
            try:
                self._start_tsumego_watch(settings, view_kind)
            except Exception as e:
                # 設定不正（例: board_sizes に数値化できない値）等で例外が Kivy のイベント
                # ループへ抜けるのを防ぐ。監視が無いだけで詰碁自体は従来どおり解けるので
                # degradation が正しい（監視は補助機能であり必須ではない）
                self.log(f"tsumego_watch: 監視の開始に失敗しました: {e}", OUTPUT_INFO)
            # 自動ループ: 出題が盤に載り切った（＝黒が着手を始められる）ことをコントローラへ知らせる。
            # 監視の開始と同じく finish_gui の末尾に置くのは、player_subtype の実効値がここで
            # 確定するため（route の判定に使う）。トークンは Game の同一性
            autoloop = getattr(self, "_autoloop", None)
            if autoloop is not None:
                game = self.game
                route = "book" if getattr(game, "tsumego_book_entry", None) else self.players_info["B"].player_subtype
                autoloop.on_problem_ready(
                    id(game),
                    getattr(game, "tsumego_app_grid", None),
                    getattr(game, "tsumego_book_key", None),
                    route,
                    log_name=os.path.basename(self._game_log_path or ""),
                )

        Clock.schedule_once(finish_gui, 0.1)

    def play_mistake_sound(self, node):
        if self.config("timer/sound") and node.played_mistake_sound is None and Theme.MISTAKE_SOUNDS:
            node.played_mistake_sound = True
            play_sound(random.choice(Theme.MISTAKE_SOUNDS))

    def load_sgf_file(self, file, fast=False, rewind=True):
        if self.contributing:
            return
        try:
            file = os.path.abspath(file)
            move_tree = KaTrainSGF.parse_file(file)
        except (ParseError, FileNotFoundError) as e:
            self.log(i18n._("Failed to load SGF").format(error=e), OUTPUT_ERROR)
            return
        self._do_new_game(move_tree=move_tree, analyze_fast=fast, sgf_filename=file)
        if not rewind:
            self.game.redo(999)

    def _do_analyze_sgf_popup(self):
        if not self.fileselect_popup:
            popup_contents = LoadSGFPopup(self)
            popup_contents.filesel.path = os.path.abspath(os.path.expanduser(self.config("general/sgf_load", ".")))
            self.fileselect_popup = I18NPopup(
                title_key="load sgf title", size=[dp(1200), dp(800)], content=popup_contents
            ).__self__

            def readfile(*_args):
                filename = popup_contents.filesel.filename
                self.fileselect_popup.dismiss()
                path, file = os.path.split(filename)
                if path != self.config("general/sgf_load"):
                    self.log(f"Updating sgf load path default to {path}", OUTPUT_DEBUG)
                    self._config["general"]["sgf_load"] = path
                popup_contents.update_config(False)
                self.save_config("general")
                self.load_sgf_file(filename, popup_contents.fast.active, popup_contents.rewind.active)

            popup_contents.filesel.on_success = readfile
            popup_contents.filesel.on_submit = readfile
        self.fileselect_popup.open()
        self.fileselect_popup.content.filesel.ids.list_view._trigger_update()

    def _do_save_game(self, filename=None):
        filename = filename or self.game.sgf_filename
        if not filename:
            return self("save-game-as-popup")
        try:
            msg = self.game.write_sgf(filename)
            self.log(msg, OUTPUT_INFO)
            self.controls.set_status(msg, STATUS_INFO, check_level=False)
        except Exception as e:
            self.log(f"Failed to save SGF to {filename}: {e}", OUTPUT_ERROR)

    def _do_save_game_as_popup(self):
        popup_contents = SaveSGFPopup(suggested_filename=self.game.generate_filename())
        save_game_popup = I18NPopup(
            title_key="save sgf title", size=[dp(1200), dp(800)], content=popup_contents
        ).__self__

        def readfile(*_args):
            filename = popup_contents.filesel.filename
            if not filename.lower().endswith(".sgf"):
                filename += ".sgf"
            save_game_popup.dismiss()
            path, file = os.path.split(filename.strip())
            if not path:
                path = popup_contents.filesel.path  # whatever dir is shown
            if path != self.config("general/sgf_save"):
                self.log(f"Updating sgf save path default to {path}", OUTPUT_DEBUG)
                self._config["general"]["sgf_save"] = path
                self.save_config("general")
            self._do_save_game(os.path.join(path, file))

        popup_contents.filesel.on_success = readfile
        popup_contents.filesel.on_submit = readfile
        save_game_popup.open()

    def load_sgf_from_clipboard(self):
        clipboard = Clipboard.paste()
        if not clipboard:
            self.controls.set_status("Ctrl-V pressed but clipboard is empty.", STATUS_INFO)
            return

        url_match = re.match(r"(?P<url>https?://[^\s]+)", clipboard)
        if url_match:
            self.log("Recognized url: " + url_match.group(), OUTPUT_INFO)
            http = urllib3.PoolManager()
            response = http.request("GET", url_match.group())
            clipboard = response.data.decode("utf-8")

        try:
            move_tree = KaTrainSGF.parse_sgf(clipboard)
        except Exception as exc:
            self.controls.set_status(
                i18n._("Failed to import from clipboard").format(error=exc, contents=clipboard[:50]), STATUS_INFO
            )
            return
        move_tree.nodes_in_tree[-1].analyze(
            self.engine, analyze_fast=False
        )  # speed up result for looking at end of game
        self._do_new_game(move_tree=move_tree, analyze_fast=True)
        self("redo", 9999)
        self.log("Imported game from clipboard.", OUTPUT_INFO)

    def on_touch_up(self, touch):
        if touch.is_mouse_scrolling:
            touching_board = self.board_gui.collide_point(*touch.pos) or self.board_controls.collide_point(*touch.pos)
            touching_control_nonscroll = self.controls.collide_point(
                *touch.pos
            ) and not self.controls.notes_panel.collide_point(*touch.pos)
            if self.board_gui.animating_pv is not None and touching_board:
                if touch.button == "scrollup":
                    self.board_gui.adjust_animate_pv_index(1)
                elif touch.button == "scrolldown":
                    self.board_gui.adjust_animate_pv_index(-1)
            elif touching_board or touching_control_nonscroll:  # scroll through moves
                if touch.button == "scrollup":
                    self("redo")
                elif touch.button == "scrolldown":
                    self("undo")
        return super().on_touch_up(touch)

    @property
    def shortcuts(self):
        return {
            k: v
            for ks, v in [
                (Theme.KEY_ANALYSIS_CONTROLS_SHOW_CHILDREN, self.analysis_controls.show_children),
                (Theme.KEY_ANALYSIS_CONTROLS_EVAL, self.analysis_controls.eval),
                (Theme.KEY_ANALYSIS_CONTROLS_HINTS, self.analysis_controls.hints),
                (Theme.KEY_ANALYSIS_CONTROLS_OWNERSHIP, self.analysis_controls.ownership),
                (Theme.KEY_ANALYSIS_CONTROLS_POLICY, self.analysis_controls.policy),
                (Theme.KEY_AI_MOVE, ("ai-move",)),
                (Theme.KEY_ANALYZE_EXTRA_EXTRA, ("analyze-extra", "extra")),
                (Theme.KEY_ANALYZE_EXTRA_EQUALIZE, ("analyze-extra", "equalize")),
                (Theme.KEY_ANALYZE_EXTRA_SWEEP, ("analyze-extra", "sweep")),
                (Theme.KEY_ANALYZE_EXTRA_ALTERNATIVE, ("analyze-extra", "alternative")),
                (Theme.KEY_SELECT_BOX, ("select-box",)),
                (Theme.KEY_RESET_ANALYSIS, ("reset-analysis",)),
                (Theme.KEY_INSERT_MODE, ("insert-mode",)),
                (Theme.KEY_PASS, ("play", None)),
                (Theme.KEY_SELFPLAY_TO_END, ("selfplay-setup", "end", None)),
                (Theme.KEY_NAV_PREV_BRANCH, ("undo", "branch")),
                (Theme.KEY_NAV_BRANCH_DOWN, ("switch-branch", 1)),
                (Theme.KEY_NAV_BRANCH_UP, ("switch-branch", -1)),
                (Theme.KEY_TIMER_POPUP, ("timer-popup",)),
                (Theme.KEY_TEACHER_POPUP, ("teacher-popup",)),
                (Theme.KEY_AI_POPUP, ("ai-popup",)),
                (Theme.KEY_CONFIG_POPUP, ("config-popup",)),
                (Theme.KEY_CONTRIBUTE_POPUP, ("contribute-popup",)),
                (Theme.KEY_STOP_ANALYSIS, ("analyze-extra", "stop")),
            ]
            for k in (ks if isinstance(ks, list) else [ks])
        }

    @property
    def popup_open(self) -> Popup:
        app = App.get_running_app()
        if app:
            first_child = app.root_window.children[0]
            return first_child if isinstance(first_child, Popup) else None

    def _on_keyboard_down(self, _keyboard, keycode, _text, modifiers):
        self.last_key_down = keycode
        self.last_key_down_modifiers = modifiers
        ctrl_pressed = "ctrl" in modifiers or ("meta" in modifiers and kivy_platform == "macosx")
        shift_pressed = "shift" in modifiers
        if self.compact_view:
            self.compact_on_key(keycode[1], ctrl_pressed)
            return
        if self.controls.note.focus:
            return  # when making notes, don't allow keyboard shortcuts
        popup = self.popup_open
        if popup:
            if keycode[1] in [
                Theme.KEY_DEEPERANALYSIS_POPUP,
                Theme.KEY_REPORT_POPUP,
                Theme.KEY_TIMER_POPUP,
                Theme.KEY_TEACHER_POPUP,
                Theme.KEY_AI_POPUP,
                Theme.KEY_CONFIG_POPUP,
                Theme.KEY_TSUMEGO_FRAME,
                Theme.KEY_CONTRIBUTE_POPUP,
            ]:  # switch between popups
                popup.dismiss()

                return
            elif keycode[1] in Theme.KEY_SUBMIT_POPUP:
                fn = getattr(popup.content, "on_submit", None)
                if fn:
                    fn()
                return
            else:
                return

        if self.contributing:
            if keycode[1] == Theme.KEY_STOP_CONTRIBUTING:
                self.engine.graceful_shutdown()
                return
            elif keycode[1] in Theme.KEY_PAUSE_CONTRIBUTE:
                self.engine.pause()
                return

        if keycode[1] == Theme.KEY_TOGGLE_CONTINUOUS_ANALYSIS:
            self.toggle_continuous_analysis(quiet=shift_pressed)
        elif keycode[1] == Theme.KEY_TOGGLE_MOVENUM:
            self.toggle_move_num()
        elif keycode[1] == Theme.KEY_TOGGLE_COORDINATES:
            self.board_gui.toggle_coordinates()
        elif keycode[1] in Theme.KEY_PAUSE_TIMER and not ctrl_pressed:
            self.controls.timer.paused = not self.controls.timer.paused
        elif keycode[1] in Theme.KEY_ZEN:
            if self.tsumego_view:
                self.tsumego_view = False  # 詰碁ビュー中はまず通常表示に戻す
            else:
                self.zen = (self.zen + 1) % 3
        elif keycode[1] in Theme.KEY_NAV_PREV:
            self("undo", 1 + shift_pressed * 9 + ctrl_pressed * 9999)
        elif keycode[1] in Theme.KEY_NAV_NEXT:
            self("redo", 1 + shift_pressed * 9 + ctrl_pressed * 9999)
        elif keycode[1] == Theme.KEY_NAV_GAME_START:
            self("undo", 9999)
        elif keycode[1] == Theme.KEY_NAV_GAME_END:
            self("redo", 9999)
        elif keycode[1] == Theme.KEY_MOVE_TREE_MAKE_SELECTED_NODE_MAIN_BRANCH:
            self.controls.move_tree.make_selected_node_main_branch()
        elif keycode[1] == Theme.KEY_NAV_MISTAKE and not ctrl_pressed:
            self("find-mistake", "undo" if shift_pressed else "redo")
        elif keycode[1] == Theme.KEY_MOVE_TREE_DELETE_SELECTED_NODE and ctrl_pressed:
            self.controls.move_tree.delete_selected_node()
        elif keycode[1] == Theme.KEY_MOVE_TREE_TOGGLE_SELECTED_NODE_COLLAPSE and not ctrl_pressed:
            self.controls.move_tree.toggle_selected_node_collapse()
        elif keycode[1] == Theme.KEY_NEW_GAME and ctrl_pressed:
            self("new-game-popup")
        elif keycode[1] == Theme.KEY_LOAD_GAME and ctrl_pressed:
            self("analyze-sgf-popup")
        elif keycode[1] == Theme.KEY_SAVE_GAME and ctrl_pressed:
            self("save-game")
        elif keycode[1] == Theme.KEY_SAVE_GAME_AS and ctrl_pressed:
            self("save-game-as-popup")
        elif keycode[1] == Theme.KEY_COPY and ctrl_pressed:
            Clipboard.copy(self.game.root.sgf())
            self.controls.set_status(i18n._("Copied SGF to clipboard."), STATUS_INFO)
        elif keycode[1] == Theme.KEY_PASTE and ctrl_pressed:
            self.load_sgf_from_clipboard()
        elif keycode[1] == Theme.KEY_NAV_PREV_BRANCH and shift_pressed:
            self("undo", "main-branch")
        elif keycode[1] == Theme.KEY_DEEPERANALYSIS_POPUP:
            self.analysis_controls.dropdown.open_game_analysis_popup()
        elif keycode[1] == Theme.KEY_TSUMEGO_FRAME:
            self.analysis_controls.dropdown.open_tsumego_frame_popup()
        elif keycode[1] == Theme.KEY_REPORT_POPUP:
            self.analysis_controls.dropdown.open_report_popup()
        elif keycode[1] == "f10" and self.debug_level >= OUTPUT_EXTRA_DEBUG:
            import yappi

            yappi.set_clock_type("cpu")
            yappi.start()
            self.log("starting profiler", OUTPUT_ERROR)
        elif keycode[1] == "f11" and self.debug_level >= OUTPUT_EXTRA_DEBUG:
            import time
            import yappi

            stats = yappi.get_func_stats()
            filename = f"callgrind.{int(time.time())}.prof"
            stats.save(filename, type="callgrind")
            self.log(f"wrote profiling results to {filename}", OUTPUT_ERROR)
        elif not ctrl_pressed:
            shortcut = self.shortcuts.get(keycode[1])
            if shortcut is not None:
                if isinstance(shortcut, Widget):
                    shortcut.trigger_action(duration=0)
                else:
                    self(*shortcut)

    def _on_keyboard_up(self, _keyboard, keycode):
        if keycode[1] in ["alt", "tab"]:
            Clock.schedule_once(lambda *_args: self._single_key_action(keycode), 0.05)

    def _single_key_action(self, keycode):
        if (
            self.controls.note.focus
            or self.compact_view  # Alt のメニューは開いている間 AI の着手を止める。Tab のモード切替も小窓では見えない
            or self.popup_open
            or keycode != self.last_key_down
            or time.time() - self.last_focus_event < 0.2  # this is here to prevent alt-tab from firing alt or tab
        ):
            return
        if keycode[1] == "alt":
            # Ctrl/Shift を押しながらの Alt は ctrl+alt+d 等の一部。グローバルホットキーが d を奪うと
            # Kivy には「Alt を押して離しただけ」に見えるので、押下時の修飾キーで見分ける
            if alt_pressed_alone(self.last_key_down_modifiers):
                self.nav_drawer.set_state("toggle")
        elif keycode[1] == "tab":
            self.play_mode.switch_ui_mode()


class KaTrainApp(MDApp):
    gui = ObjectProperty(None)
    language = StringProperty(DEFAULT_LANGUAGE)

    def __init__(self):
        super().__init__()

    def is_valid_window_position(self, left, top, width, height):
        try:
            from screeninfo import get_monitors
            monitors = get_monitors()
            for monitor in monitors:
                if (left >= monitor.x and left + width <= monitor.x + monitor.width and
                    top >= monitor.y and top + height <= monitor.y + monitor.height):
                    return True
            return False
        except Exception as e:
            return True # yolo

    def build(self):
        self.icon = ICON  # how you're supposed to set an icon

        self.title = f"KaTrain v{VERSION}"
        self.theme_cls.theme_style = "Dark"
        self.theme_cls.primary_palette = "Gray"
        self.theme_cls.primary_hue = "200"

        kv_file = find_package_resource("katrain/gui.kv")
        popup_kv_file = find_package_resource("katrain/popups.kv")
        resource_add_path(PATHS["PACKAGE"] + "/fonts")
        resource_add_path(PATHS["PACKAGE"] + "/sounds")
        resource_add_path(PATHS["PACKAGE"] + "/img")
        resource_add_path(os.path.abspath(os.path.expanduser(DATA_FOLDER)))  # prefer resources in .katrain

        # 選択中の盤面テーマと ~/.katrain/theme*.json のベタ置きを適用する。
        # kv は widget 生成時に Theme.* を評価するので、Builder.load_file より前に済ませる。
        theme_manager.apply_theme(theme_manager.startup_theme_name())

        Theme.DEFAULT_FONT = resource_find(Theme.DEFAULT_FONT)
        Builder.load_file(kv_file)

        Window.bind(on_request_close=self.on_request_close)
        Window.bind(on_dropfile=lambda win, file: self.gui.load_sgf_file(file.decode("utf8")))
        self.gui = KaTrainGui()
        Builder.load_file(popup_kv_file)

        win_left = win_top = win_size = None
        if self.gui.config("ui_state/restoresize", True):
            win_size = self.gui.config("ui_state/size", [])
            win_left = self.gui.config("ui_state/left", None)
            win_top = self.gui.config("ui_state/top", None)
        if not win_size:
            window_scale_fac = 1
            try:
                from screeninfo import get_monitors

                for m in get_monitors():
                    window_scale_fac = min(window_scale_fac, (m.height - 100) / 1000, (m.width - 100) / 1300)
            except Exception as e:
                window_scale_fac = 0.85
            win_size = [1300 * window_scale_fac, 1000 * window_scale_fac]
        self.gui.log(f"Setting window size to {win_size} and position to {[win_left, win_top]}", OUTPUT_DEBUG)
        Window.size = (win_size[0], win_size[1])
        if win_left is not None and win_top is not None and self.is_valid_window_position(win_left, win_top, win_size[0], win_size[1]):
            Window.left = win_left
            Window.top = win_top
        if COMPACT_LAUNCH:
            # 全体表示の窓を見せずに小窓で始める。戻り先は上で決めた普段の窓
            full = {"size": list(win_size), "left": Window.left, "top": Window.top, "maximized": False}
            self.gui.compact_enter(full=full)

        return self.gui

    def on_language(self, _instance, language):
        self.gui.log(f"Switching language to {language}", OUTPUT_INFO)
        i18n.switch_lang(language)
        self.gui._config["general"]["lang"] = language
        self.gui.save_config()
        if self.gui.game:
            self.gui.update_state()
            self.gui.controls.set_status("", STATUS_INFO)

    def webbrowser(self, site_key):
        websites = {
            "homepage": HOMEPAGE + "#manual",
            "support": HOMEPAGE + "#support",
            "contribute:signup": "http://katagotraining.org/accounts/signup/",
            "engine:help": HOMEPAGE + "/blob/master/ENGINE.md",
        }
        if site_key in websites:
            webbrowser.open(websites[site_key])

    def on_start(self):
        self.language = self.gui.config("general/lang")
        self.gui.start()
        if COMPACT_LAUNCH:
            self.gui.compact_restore_strategy()

    def on_request_close(self, *_args, source=None):
        if source == "keyboard":
            return True  # do not close on esc
        if getattr(self, "gui", None):
            self.gui.play_mode.save_ui_state()
            full = self.gui.compact_close_geometry() or {"size": list(Window._size), "top": Window.top, "left": Window.left}
            for key in ("size", "top", "left"):
                self.gui._config["ui_state"][key] = full[key]
            self.gui.save_config("ui_state")
            if self.gui.engine:
                self.gui.engine.shutdown(finish=None)

    def signal_handler(self, _signal, _frame):
        if self.gui.debug_level >= OUTPUT_DEBUG:
            print("TRACEBACKS")
            for threadId, stack in sys._current_frames().items():
                print(f"\n# ThreadID: {threadId}")
                for filename, lineno, name, line in traceback.extract_stack(stack):
                    print(f"\tFile: {filename}, line {lineno}, in {name}")
                    if line:
                        print(f"\t\t{line.strip()}")
        self.stop()


def run_app():
    class CrashHandler(ExceptionHandler):
        def handle_exception(self, inst):
            ex_type, ex, tb = sys.exc_info()
            trace = "".join(traceback.format_tb(tb))
            app = MDApp.get_running_app()

            if app and app.gui:
                app.gui.log(
                    f"Exception {inst.__class__.__name__}: {', '.join(repr(a) for a in inst.args)}\n{trace}",
                    OUTPUT_ERROR,
                )
            else:
                print(f"Exception {inst.__class__}: {inst.args}\n{trace}")
            return ExceptionManager.PASS

    ExceptionManager.add_handler(CrashHandler())
    app = KaTrainApp()
    signal.signal(signal.SIGINT, app.signal_handler)
    app.run()


if __name__ == "__main__":
    run_app()
