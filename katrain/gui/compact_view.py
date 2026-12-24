"""KaTrain の窓を小窓（盤面監視用の小さい表示）に切り替える（spec 2026-12-22-compact-window-design.md）。

窓は1つのまま、中身と大きさを切り替える。エンジン・対局・監視はそのまま動き続ける。

    全体表示（従来の画面） ⇔ 小窓「グラフ＋レポート」 ⇔ 小窓「盤」

`KaTrainGui` に混ぜて使う。`compact_guard_capture` 以外は Kivy スレッドから呼ぶこと。
"""

import os
import threading
import time

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.properties import BooleanProperty, NumericProperty, OptionProperty, StringProperty

from katrain.core import compact_window as cw
from katrain.core.constants import (
    AI_DEFAULT,
    AI_TSUMEGO,
    AI_TSUMEGO_SOLVER,
    OUTPUT_ERROR,
    OUTPUT_INFO,
    PLAYER_AI,
    PLAYER_HUMAN,
    PLAYING_NORMAL,
    PRIORITY_GAME_ANALYSIS,
)
from katrain.core.engine import BaseEngine
from katrain.gui.theme import Theme

TICK_SEC = 0.5
CAPTURE_GUARD_SETTLE_SEC = 0.05  # 除外を掛けてから次の画面合成に反映されるまで待つ
# SDL は既定で「窓を前に出しただけのクリック」を捨てる＝対局アプリを触った直後は、小窓のボタンが1回目に必ず空振りする
CLICK_THROUGH_HINT = "SDL_MOUSE_FOCUS_CLICKTHROUGH"  # SDL がクリックのたびに読むので、動作中でも切り替わる
REPEAT_PRESS_SEC = 0.6  # 監視ボタンをこの間隔より短く続けて押したら1回とみなす（止めた直後にまた始めない）
RULES_SETTLE_SEC = 0.8  # コミを続けて押す間は待ち、最後に押してからこの時間で対局へ1回だけ反映する
FOCUS_CLICK_SEC = 0.3  # 窓が前に出てからこの時間内のクリックは、前に出すためのクリックとみなす（盤だけ）


def step_komi(komi, delta):
    """コミを delta だけ動かす。KataGo が受け取れる 0.5 目刻み・±150 目に収める"""
    return max(-150.0, min(150.0, round((komi + delta) * 2) / 2))


def rules_name(ruleset):
    """棋譜や設定のルール → KataGo の名前。細かい指定（dict）の棋譜は名前が無いので \"\""""
    rules = BaseEngine.get_rules(str(ruleset))
    return rules if isinstance(rules, str) else ""


def strategy_side(players_info):
    """小窓で選んだ戦略を入れる側。AI が片方だけならその側、それ以外（両方人間・両方 AI）は白"""
    ai_sides = [bw for bw, info in players_info.items() if info.ai]
    return ai_sides[0] if len(ai_sides) == 1 else "W"


class CompactViewMixin:
    compact_view = OptionProperty("", options=["", *cw.PAGES])  # "" ＝全体表示
    compact_watching = BooleanProperty(False)  # 対局の監視か観戦が動いている（ボタンの文字）
    compact_rules = StringProperty("japanese")  # 小窓に出すルールとコミ（_compact_sync_rules が合わせる）
    compact_komi = NumericProperty(6.5)
    compact_note = StringProperty("")  # 監視の知らせが無いときに出す文（エンジンの起動中・エラーなど）

    _compact_full = None  # 全体表示に戻すときの窓 {"size": [w, h], "left": x, "top": y, "maximized": bool}
    _compact_hwnd = None
    _compact_tick_event = None
    _compact_excluded = False
    _compact_exclusion_failed = False
    _compact_bound = False
    _compact_board_located = False  # 監視が盤の位置をつかんでいる（開始待ちの間は False）
    _compact_rules_event = None
    _compact_rules_pending = None  # 選んだ値をまだ反映していない対局（Game）。この間は表示を対局の値に戻さない
    _compact_focused_at = float("-inf")
    _compact_pressed_at = float("-inf")

    # --- 設定（ui_state/compact: page / report / board / strategy） ---
    def _compact_state(self):
        ui_state = self._config.setdefault("ui_state", {})
        if not isinstance(ui_state.get("compact"), dict):
            ui_state["compact"] = {}
        return ui_state["compact"]

    # --- 切り替え ---
    def compact_toggle_page(self):
        """全体表示なら小窓へ（前回のページ）、小窓ならもう一方のページへ"""
        if not cw.available():
            self.log("compact: 小窓は Windows 専用です", OUTPUT_INFO)
            return
        if self.popup_open:
            return  # 設定画面などを開いたまま縮めると操作できなくなる
        if self.compact_view:
            minimized = cw.is_minimized(self._compact_hwnd)  # しまった小窓を呼び戻しただけ＝ページは替えない
            self.compact_enter(self.compact_view if minimized else cw.other_page(self.compact_view))
        else:
            self.compact_enter(self._compact_state().get("page"))

    def compact_enter(self, page=None, full=None):
        """小窓にする／小窓のページを替える。full は起動時に全体表示を経ずに小窓で始めるときの、戻り先の窓"""
        page = page if page in cw.PAGES else cw.PAGE_REPORT
        hwnd = self._compact_hwnd = Window.get_window_info().window
        if cw.is_minimized(hwnd):
            cw.restore_without_focus(hwnd)
        previous = None
        if self.compact_view:
            previous = cw.visible_rect(hwnd)
            self._compact_remember()
        else:
            maximized = cw.is_maximized(hwnd)
            if maximized:
                cw.restore_without_focus(hwnd)
            self._compact_full = full or self._compact_current_geometry(hwnd, maximized)
            self.nav_drawer.set_state("close", animation=False)  # 開いたままだと AI が着手しない
        app, board = self._compact_app_rects()
        margins = cw.frame_margins(hwnd)
        size = cw.outer_size(self._compact_page_size(page), margins)
        min_size = cw.outer_size([round(dp(v)) for v in cw.PAGE_MIN_SIZES[page]], margins)
        try:
            area = cw.work_area(app or previous or cw.visible_rect(hwnd))
        except OSError as e:
            self.log(f"compact: 作業領域が分からないため小窓にできません: {e}", OUTPUT_ERROR)
            return
        if previous is not None:
            rect = cw.switch_rect(previous, size, min_size, area, app, board)
        else:
            rect = cw.pick_rect(area, size, min_size, app, board, cw.parse_saved_rect(self._compact_state().get(page)))
        self.compact_view = page
        self._compact_state()["page"] = page
        self.compact_screens.current = "compact" if page == cw.PAGE_REPORT else "gui"
        if getattr(self, "_board_watcher", None) is not None:
            self._compact_set_excluded(True)  # 監視中なら、最前面に出す前に写らないようにしておく
        self._compact_apply(cw.client_rect(rect, margins))
        Window.always_on_top = not self._compact_exclusion_failed
        if self._compact_tick_event is None:
            self._compact_tick_event = Clock.schedule_interval(self._compact_tick, TICK_SEC)
        self._compact_tick()
        self._compact_accept_first_click(True)
        self.log(f"compact: 小窓（{page}）{rect} アプリ={app} 盤={board}", OUTPUT_INFO)
        if self.game:
            if page == cw.PAGE_REPORT:
                self.compact_panel.update(self.game.current_node)
                self.compact_panel.refresh_report()
            self.update_state(redraw_board=True)
            self.compact_sync_players()
            self._sync_engine_board_len()

    def compact_exit(self):
        """全体表示（従来の画面・元の大きさと場所）に戻す"""
        if not self.compact_view:
            return
        self._compact_remember()
        self.save_config("ui_state")
        if self._compact_tick_event is not None:
            self._compact_tick_event.cancel()
            self._compact_tick_event = None
        self.compact_view = ""
        self._compact_accept_first_click(False)
        self.compact_screens.current = "gui"
        Window.always_on_top = False
        self._compact_set_excluded(False)
        full, self._compact_full = self._compact_full, None
        if full:
            self._compact_apply((full["left"], full["top"], *full["size"]))
            if full.get("maximized"):
                Window.maximize()
        self.update_state(redraw_board=True)
        self._sync_engine_board_len()

    def compact_run_in_full(self, fn):
        """小窓なら全体表示に戻してから fn を呼ぶ（設定画面などは小窓の大きさでは操作できない）"""
        delay = -1
        if self.compact_view:
            self.compact_exit()
            delay = 0.2  # 窓の大きさが変わってから開く
        Clock.schedule_once(lambda _dt: fn(), delay)

    def compact_open_ai_settings(self):
        """AI の設定画面を全体表示で開き、閉じたら小窓に戻る"""
        page, strategy = self.compact_view, self.compact_panel.strategy.selected[1]

        def open_popup():
            self._do_ai_popup()
            popup = self.ai_settings_popup
            popup.content.ai_select.select_key(strategy)  # 画面は使い回しなので、小窓で選んでいる戦略に合わせる

            def back(*_args):
                popup.unbind(on_dismiss=back)
                Clock.schedule_once(lambda _dt: self.compact_enter(page), 0.2)

            popup.bind(on_dismiss=back)

        self.compact_run_in_full(open_popup)

    def compact_on_key(self, key, ctrl_pressed):
        """小窓のキー操作。盤の表示の切り替えと、全体表示への復帰だけを受ける（対局を動かすキーは誤操作になる）"""
        if ctrl_pressed:
            return
        if key in Theme.KEY_ZEN:
            self.compact_exit()
        elif self.compact_view == cw.PAGE_BOARD:
            if key == Theme.KEY_TOGGLE_MOVENUM:
                self.toggle_move_num()
            elif key == Theme.KEY_TOGGLE_COORDINATES:
                self.board_gui.toggle_coordinates()
            elif key in (
                Theme.KEY_ANALYSIS_CONTROLS_SHOW_CHILDREN,
                Theme.KEY_ANALYSIS_CONTROLS_EVAL,
                Theme.KEY_ANALYSIS_CONTROLS_HINTS,
                Theme.KEY_ANALYSIS_CONTROLS_POLICY,
                Theme.KEY_ANALYSIS_CONTROLS_OWNERSHIP,
            ):
                self.shortcuts[key].trigger_action(duration=0)

    # --- 監視・戦略 ---
    def compact_toggle_watch(self):
        now = time.monotonic()
        repeated, self._compact_pressed_at = now - self._compact_pressed_at < REPEAT_PRESS_SEC, now
        if repeated:
            return
        if self._spectate_session is not None:
            self("spectate-stop")
            return
        # 盤の読み取りは時間がかかるので、ホットキーと同じくワーカースレッドで行う。
        # 押したときの表示どおりに動かす（もう始まっている・止まっているなら何もしない）
        want = "stop" if self.compact_watching else "start"
        threading.Thread(target=self._board_watch_trigger, args=(want,), daemon=True).start()

    def compact_select_strategy(self, subtype):
        """小窓で戦略が選ばれた。AI が居なければ覚えるだけにする（読み込んだ棋譜の続きを AI が打ち始めないように）"""
        self._compact_state()["strategy"] = subtype
        if any(info.ai for info in self.players_info.values()):
            self._compact_set_ai(subtype)
        else:
            self._sync_engine_board_len()

    def compact_prepare_watch(self):
        """小窓から監視を始めるとき、片方だけ AI になっていなければ、選ばれている戦略を AI に入れる"""
        if self.compact_view and sum(bool(info.ai) for info in self.players_info.values()) != 1:
            self._compact_set_ai(self.compact_panel.strategy.selected[1])

    def _compact_set_ai(self, subtype):
        side = strategy_side(self.players_info)
        info = self.players_info[side]
        human = "W" if side == "B" else "B"
        if self.players_info[human].ai:
            self.update_player(human, player_type=PLAYER_HUMAN, player_subtype=PLAYING_NORMAL)
        if not info.ai or info.player_subtype != subtype:  # 表示を合わせるための更新（同じ戦略）では何もしない
            self.update_player(side, player_type=PLAYER_AI, player_subtype=subtype)

    # --- ルールとコミ ---
    def compact_select_rules(self, rules, komi):
        """小窓でルールとコミが選ばれた。設定（game/rules・game/komi）はすぐ、監視中の対局へは押し終わってから反映する"""
        rules = rules or self.compact_rules
        if (rules, komi) == (self.compact_rules, self.compact_komi):
            return
        self.compact_rules, self.compact_komi = rules, komi
        spectating = self._spectate_session is not None
        if not spectating:  # 観戦の値はその対局だけのもの＝自分の対局の設定には残さない
            self._config["game"].update(rules=rules, komi=komi)
            self.save_config("game")
            self._sync_engine_board_len()  # 開始待ちの準備（空の盤の初手）を新しい値でやり直す
        if spectating or getattr(self, "_board_watch_kind", None) == "game":
            self._compact_rules_pending = self.game
            if self._compact_rules_event is not None:
                self._compact_rules_event.cancel()
            self._compact_rules_event = Clock.schedule_once(self._compact_send_rules, RULES_SETTLE_SEC)

    def compact_step_komi(self, delta):
        self.compact_select_rules(None, step_komi(self.compact_komi, delta))

    def _compact_send_rules(self, _dt=None):
        self._compact_rules_event = None
        if self._compact_rules_pending is self.game:  # 待つ間に次の対局が始まったら、そちらは設定の値で始まっている
            self("compact-rules", self.compact_rules, self.compact_komi)

    def _do_compact_rules(self, rules, komi):
        """監視・観戦中の対局に反映する（メッセージループ）"""
        try:
            if self._spectate_session is not None:
                self._do_spectate_info(rules, komi, None, None, None)
            elif getattr(self, "_board_watch_kind", None) == "game":
                self._compact_set_game_rules(rules, komi)
        finally:
            if self._compact_rules_event is None:  # 反映を待つ間にまた押されていたら、その分が済むまで残す
                self._compact_rules_pending = None

    def compact_align_rules(self):
        """小窓から監視を始めるとき: 盤が同じで開いている碁をそのまま使う場合も、小窓に出ているルールとコミにする"""
        if self.compact_view:
            self._compact_set_game_rules(self.config("game/rules", "japanese"), self.config("game/komi", 6.5))

    def _compact_set_game_rules(self, rules, komi):
        """開いている碁のルールとコミを替え、違っていたら解析をやり直す。AI が打つ今の局面だけ先に、通常の読みで行う"""
        from katrain.core.board_spectate import komi_offset_after_rules_change

        game, rules, komi = self.game, rules_name(rules), float(komi)
        root, engines = game.root, game.engines
        if (rules_name(root.ruleset), root.komi) == (rules, komi):
            return
        self.log(f"compact: ルールとコミを {root.ruleset}・{root.komi:g} から {rules}・{komi:g} に変えました", OUTPUT_INFO)
        root.set_property("RU", rules)
        root.set_property("KM", komi)
        offset = komi_offset_after_rules_change(rules, getattr(game, "capture_base", None))
        if offset is not None:
            root.engine_komi_offset = offset
        self.engine.on_new_game()  # 走っている古いコミの問い合わせを先に捨てる（遅れて届いた結果を混ぜない）
        current = game.current_node
        for node in game.root.nodes_in_tree:
            node.clear_analysis()
        current.analyze(engines[current.next_player])
        for node in game.root.nodes_in_tree:
            if node is not current:
                node.analyze(engines[node.next_player], priority=PRIORITY_GAME_ANALYSIS, analyze_fast=True)

    def _compact_sync_rules(self):
        """表示を合わせる: 監視・観戦中はその対局の値、それ以外は次の対局に使う設定の値"""
        if self._compact_rules_pending is not None and self._compact_rules_pending is self.game:
            return
        live = self._spectate_session is not None or getattr(self, "_board_watch_kind", None) == "game"
        if live and self.game:
            self.compact_rules, self.compact_komi = rules_name(self.game.root.ruleset), self.game.root.komi
        else:
            self.compact_rules = rules_name(self.config("game/rules", "japanese"))
            self.compact_komi = float(self.config("game/komi", 6.5))

    def compact_restore_strategy(self):
        """小窓で起動したとき: KaTrain は両者人間で始まるので、前回の戦略を入れてすぐ監視を始められるようにする"""
        if not any(info.ai for info in self.players_info.values()):
            self._compact_set_ai(self._compact_saved_strategy())
        self.compact_sync_players()

    def _compact_saved_strategy(self):
        saved = self._compact_state().get("strategy")
        return saved if saved in self.compact_panel.strategy.value_refs else AI_DEFAULT

    def compact_sync_players(self):
        """対局者の設定が変わった（監視の開始で色が入れ替わる・全体表示で変えた）ので小窓の表示を合わせる"""

        def sync(_dt):
            info = self.players_info[strategy_side(self.players_info)]
            if info.ai:
                if info.player_subtype not in (
                    AI_TSUMEGO,
                    AI_TSUMEGO_SOLVER,
                ):  # 詰碁の取り込みが入れる戦略では監視できない
                    self._compact_state()["strategy"] = info.player_subtype
                self.compact_panel.strategy.select_key(info.player_subtype)
            elif self.compact_view:
                self.compact_panel.strategy.select_key(self._compact_saved_strategy())
            self.compact_panel.update_players(self.players_info)

        Clock.schedule_once(sync, 0)

    # --- 窓 ---
    def _compact_current_geometry(self, hwnd, maximized):
        margins, outer = cw.frame_margins(hwnd), cw.visible_rect(hwnd)
        left, top, width, height = cw.client_rect(outer, margins)
        return {"size": [width, height], "left": left, "top": top, "maximized": maximized}

    def _compact_page_size(self, page):
        """ページの大きさ（クライアント領域・px）。ユーザーが広げた／縮めた大きさを覚えていればそれ"""
        saved = cw.parse_saved_rect(self._compact_state().get(page))
        if saved is None:
            return tuple(round(dp(v)) for v in cw.PAGE_SIZES[page])
        margins = cw.frame_margins(self._compact_hwnd)
        _left, _top, width, height = cw.client_rect(saved, margins)
        return width, height

    def _compact_apply(self, client):
        left, top, width, height = client
        Window.size = (width, height)
        Window.left, Window.top = left, top

    def _compact_app_rects(self):
        """(対局アプリの窓, 盤) の画面座標。見つからなければ None"""
        from katrain.core.tsumego_capture import CaptureError, find_window_rect

        title = (self._config.get("board_watch") or {}).get("window_title") or "BlueStacks"
        try:
            app = find_window_rect(title)
        except CaptureError:
            return None, None
        reader = getattr(self, "_board_watch_reader", None)
        return app, reader.board_screen_rect() if reader is not None else None

    def _compact_avoid_board(self):
        """監視が始まって盤の位置が分かった。小窓が盤に掛かっていたら（アプリより先に開いた場合など）置き直す"""
        app, board = self._compact_app_rects()
        rect = cw.visible_rect(self._compact_hwnd)
        if not cw.overlap_area(rect, board):
            return
        margins = cw.frame_margins(self._compact_hwnd)
        size = (rect[2] - rect[0], rect[3] - rect[1])
        min_size = cw.outer_size([round(dp(v)) for v in cw.PAGE_MIN_SIZES[self.compact_view]], margins)
        moved = cw.pick_rect(cw.work_area(app), size, min_size, app, board)
        self._compact_apply(cw.client_rect(moved, margins))
        self.log(f"compact: 盤に掛かっていたため小窓を {rect} から {moved} へ移しました", OUTPUT_INFO)

    def _compact_remember(self):
        hwnd = self._compact_hwnd
        if self.compact_view and hwnd and not cw.is_minimized(hwnd) and not cw.is_maximized(hwnd):
            self._compact_state()[self.compact_view] = list(cw.visible_rect(hwnd))

    def compact_close_geometry(self):
        """終了時に保存する全体表示の窓。小窓のまま終了しても、次に普通に起動した窓が小さくならない"""
        if not self.compact_view:
            return None
        self._compact_remember()
        return self._compact_full

    # --- 1回目のクリック ---
    def _compact_accept_first_click(self, accept):
        """小窓の間だけ、対局アプリから移ってきた1回目のクリックを受け取る（全体表示は従来どおり前に出るだけ）"""
        if accept:
            os.environ[CLICK_THROUGH_HINT] = "1"
        else:
            os.environ.pop(CLICK_THROUGH_HINT, None)
        if not self._compact_bound:
            self._compact_bound = True
            Window.bind(
                focus=self._compact_on_focus,
                on_touch_down=self._compact_skip_focus_click,
                on_touch_move=self._compact_skip_focus_click,
                on_touch_up=self._compact_skip_focus_click,
            )
            self.bind(board_watch_status=self._compact_on_status)

    def _compact_on_focus(self, _window, focused):
        if focused:
            self._compact_focused_at = time.monotonic()

    def _compact_skip_focus_click(self, _window, touch):
        """小窓の盤では、窓を前に出しただけのクリックで石を打たない（True を返すと部品に届かない）"""
        if self.compact_view == cw.PAGE_BOARD and "compact_skip" not in touch.ud:
            recent = time.monotonic() - self._compact_focused_at < FOCUS_CLICK_SEC
            touch.ud["compact_skip"] = recent and self.board_gui.collide_point(*self.board_gui.to_widget(*touch.pos))
        return bool(touch.ud.get("compact_skip"))

    def _compact_on_status(self, *_args):
        if self.compact_view:
            self._compact_tick()  # 監視が始まった・止まった＝ボタンの文字を 0.5 秒待たずに替える

    # --- 画面キャプチャからの除外 ---
    def compact_guard_capture(self):
        """監視がアプリの画面を読む直前に呼ぶ（ワーカースレッド可）。最前面の小窓が盤に掛かっていても写らないようにする"""
        if self.compact_view and not self._compact_excluded:
            self._compact_set_excluded(True)
            time.sleep(CAPTURE_GUARD_SETTLE_SEC)

    def _compact_set_excluded(self, excluded):
        if excluded == self._compact_excluded or not self._compact_hwnd:
            return
        if cw.set_capture_excluded(self._compact_hwnd, excluded):
            self._compact_excluded = excluded
        elif excluded and not self._compact_exclusion_failed:
            # 除外できない環境では最前面をやめる（盤に重なると監視が石を読み違える）
            self._compact_exclusion_failed = True
            self.log("compact: 小窓を画面キャプチャから除外できないため、最前面表示をやめます", OUTPUT_ERROR)
            Clock.schedule_once(lambda _dt: setattr(Window, "always_on_top", False), 0)

    def _compact_tick(self, _dt=None):
        """小窓の間だけ 0.5 秒ごと: ボタンの状態と、画面キャプチャからの除外を実際の監視に合わせる"""
        watching = getattr(self, "_board_watcher", None) is not None
        # 開始待ち（kind="waiting"）の間は盤の位置が分からない。盤が決まって監視に移ったときに避ける
        located = watching and getattr(self, "_board_watch_kind", None) != "waiting"
        if located and not self._compact_board_located:
            self._compact_avoid_board()
        self._compact_board_located = located
        self.compact_watching = watching
        # 監視していない間は除外しない＝ユーザーが小窓のスクリーンショットを撮れる
        busy = getattr(self, "_board_watch_busy", False) or getattr(self, "_tsumego_capture_busy", False)
        self._compact_set_excluded(watching or busy)
        self._compact_sync_rules()
        self.compact_note = self.controls.status.text
