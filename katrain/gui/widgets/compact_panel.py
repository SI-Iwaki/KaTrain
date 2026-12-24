"""小窓の中身（spec 2026-12-22-compact-window-design.md）。

- `CompactBar`: 監視の状態と、監視の開始／停止・ページ切り替え・全体表示のボタン。どちらのページにも出る
- `CompactPanel`: 「グラフ＋レポート」のページ。評価レポートは表の部品を1度だけ作り、値だけ書き換える
  （着手のたびに作り直すと KivyMD／Kivy の observer が溜まって遅くなる＝.claude/rules/gui.md）
"""

from kivy.clock import Clock
from kivy.lang import Builder
from kivy.properties import BooleanProperty, NumericProperty, ObjectProperty, StringProperty
from kivy.uix.boxlayout import BoxLayout

from katrain.core.ai import game_report
from katrain.core.lang import i18n
from katrain.core.sgf_parser import Move
from katrain.gui.kivyutils import SizedRectangleButton, TableCellLabel, TableStatLabel
from katrain.gui.theme import Theme
from katrain.gui.widgets.graph import ScoreGraph
from katrain.gui.widgets.shortcut_hints import ShortcutHints  # noqa: F401  (下の kv で使う)

# ワンクリックで選べる組み合わせ（ルール, コミ）。中国 7.5 は野狐囲碁の中国ルール（3又3/4子）
RULE_PRESETS = (("japanese", 6.5), ("chinese", 7.0), ("chinese", 7.5))
SHORT_RULES = {"japanese": "compact:japanese", "chinese": "compact:chinese"}  # ほかのルールは対局設定と同じ名前


def rules_text(translate, rules, komi):
    """「中国 7.5」。translate は kv から i18n._ を渡す（kv の式に書いてあると、言語が替わったときに表示も替わる）"""
    return f"{translate(SHORT_RULES.get(rules, rules)) if rules else '?'} {komi:g}"


REPORT_INTERVAL = 1.0  # 評価レポートの計算し直しは最短でもこの間隔（解析の途中経過が届くたびには計算しない）

# (訳文のキー, 書式, game_report の統計名, 棒の満量, 大きいほど良いか)。評価レポート（GameReportPopup）と同じ4項目
REPORT_STATS = (
    ("compact:accuracy", "{:.1f}", "accuracy", 100, True),
    ("compact:meanloss", "{:.2f}", "mean_ptloss", 5, False),
    ("compact:topmove", "{:.1%}", "ai_top_move", 1, True),
    ("compact:top5", "{:.1%}", "ai_top5_move", 1, True),
)

# 評価レポートのタブ (訳文のキー, game_report の depth_filter＝盤の広さに対する手数の割合)。評価レポート（popups.kv）と同じ区切り
REPORT_PHASES = (("Entire Game", None), ("Opening", (0, 0.14)), ("Midgame", (0.14, 0.4)), ("Endgame", (0.4, 10)))


def report_rows(sum_stats, histogram, player_ptloss, thresholds, eval_colors):
    """game_report の結果 → 表の行 [(見出し, 見出しの色 or None, {"B"/"W": (文字, 値, 満量, 棒の色)})]。

    前半は基本統計（見出しは訳文のキー）、後半は損失の区分ごとの手数（良い手が上・見出しはそのまま出す文字）
    """
    rows = []
    for key, fmt, stat, scale, more_is_better in REPORT_STATS:
        cells = {}
        for bw in "BW":
            value = sum_stats[bw].get(stat)
            other = sum_stats[Move.opponent_player(bw)].get(stat, 0)
            better = ((value or 0) < other) ^ more_is_better
            text = "" if value is None else fmt.format(value)
            cells[bw] = (text, value or 0, scale, Theme.STAT_BETTER_COLOR if better else Theme.STAT_WORSE_COLOR)
        rows.append((key, None, cells))
    labels = [f"≥ {pt}" if pt > 0 else f"< {thresholds[-2]}" for pt in thresholds]
    colors = [[cp * 0.75 for cp in color[:3]] + [1] for color in eval_colors]
    for i, (label, color) in enumerate(zip(labels[::-1], colors[::-1])):
        cells = {bw: (str(histogram[i][bw]), histogram[i][bw], len(player_ptloss[bw]) + 1e-6, color) for bw in "BW"}
        rows.append((label, color, cells))
    return rows


class CompactGraph(ScoreGraph):
    """見るだけのグラフ。クリックで局面を戻さない（監視中に過去の局面へ移ると手の取り込みが止まる）"""

    def on_touch_down(self, touch):
        return False

    def on_touch_move(self, touch):
        return False

    def on_touch_up(self, touch):
        return False


class CompactStatCell(TableStatLabel):
    pass


class CompactLabelCell(TableCellLabel):
    pass


class CompactBar(BoxLayout):
    rules_text = staticmethod(rules_text)
    # rebind: 部品ができる時点では app.gui がまだ None。入った後の board_watch_status などの変化にも追従させる
    katrain = ObjectProperty(None, allownone=True, rebind=True)


class CompactPreset(SizedRectangleButton):
    """ルールとコミの組み合わせを1つ選ぶボタン。今の値と同じものが明るくなる"""

    presets = RULE_PRESETS
    rules_text = staticmethod(rules_text)
    index = NumericProperty(0)
    katrain = ObjectProperty(None, allownone=True, rebind=True)

    def is_current(self, rules, komi):
        return (rules, komi) == self.presets[self.index]


class CompactLayer(SizedRectangleButton):
    """重ね描きの種類を1つ出す・消すボタン。見えている間は明るくなる"""

    layer = StringProperty("")
    shown = BooleanProperty(False)
    katrain = ObjectProperty(None, allownone=True, rebind=True)


class CompactPhase(SizedRectangleButton):
    """評価レポートの範囲（全局・序盤・中盤・終盤）を選ぶタブ。選んでいるものが明るくなる"""

    phases = REPORT_PHASES
    index = NumericProperty(0)
    selected = BooleanProperty(False)


class CompactPanel(BoxLayout):
    katrain = ObjectProperty(None, allownone=True)
    report_phase = NumericProperty(0)  # REPORT_PHASES の番号
    winrate_text = StringProperty("")
    score_text = StringProperty("")
    black_name = StringProperty("")
    white_name = StringProperty("")

    def __init__(self, **kwargs):
        self._game = None
        self._rows = []  # [(黒のセル, 見出しのセル, 白のセル)]
        super().__init__(**kwargs)
        self._report_trigger = Clock.create_trigger(self.refresh_report, REPORT_INTERVAL)

    def update(self, node):
        """局面か解析が変わった。グラフと形勢の文字はすぐ、レポートは間隔を空けて更新する"""
        game = self.katrain.game
        if game is not self._game:
            self._game = game
            self.report_phase = 0  # 終盤のまま次の対局に入ると、表がずっと空になる
            self.graph.initialize_from_game(game.root)
            self.winrate_text = self.score_text = ""
        self.graph.update_value(node)
        if node.analysis_exists:  # 解析待ちの間は直前の値を残す（着手のたびに消えて点滅しない）
            self.winrate_text = node.format_winrate() or ""
            self.score_text = node.format_score() or ""
        self._report_trigger()

    def select_phase(self, index):
        self.report_phase = index
        self.refresh_report()

    def refresh_report(self, *_args):
        katrain = self.katrain
        if katrain is None or katrain.game is None:
            return
        thresholds = katrain.config("trainer/eval_thresholds")
        colors = Theme.EVAL_COLORS[katrain.config("trainer/theme")]
        depth_filter = REPORT_PHASES[self.report_phase][1]
        report = game_report(katrain.game, thresholds=thresholds, depth_filter=depth_filter)
        rows = report_rows(*report, thresholds, colors)
        self._ensure_rows(len(rows))
        for (black, label, white), (title, color, cells) in zip(self._rows, rows):
            label.text = i18n._(title) if color is None else title
            label.background_color = color or Theme.BOX_BACKGROUND_COLOR
            for cell, bw in ((black, "B"), (white, "W")):
                cell.text, cell.value, cell.scale, cell.bar_color = cells[bw]

    def _ensure_rows(self, count):
        """表の部品は行数が変わったとき（評価のしきい値の数を変えたとき）だけ作る"""
        if len(self._rows) == count:
            return
        self.table.clear_widgets()
        self._rows = []
        for _ in range(count):
            row = (CompactStatCell(side="left"), CompactLabelCell(), CompactStatCell(side="right"))
            self._rows.append(row)
            for cell in row:
                self.table.add_widget(cell)

    def update_players(self, players_info):
        for bw, info in players_info.items():
            name = i18n._(info.player_subtype) if info.ai else (info.name or i18n._(info.player_type))
            setattr(self, "black_name" if bw == "B" else "white_name", name)


Builder.load_string("""
#:import Theme katrain.gui.theme.Theme
#:import i18n katrain.core.lang.i18n
#:import cjk_wrap_friendly katrain.gui.ai_help.cjk_wrap_friendly
#:import AI_STRATEGIES_RECOMMENDED_ORDER katrain.core.constants.AI_STRATEGIES_RECOMMENDED_ORDER

<CompactButton@SizedRectangleButton>:
    size_hint: 1, None
    height: dp(26)
    _font_size: sp(12)
    font_name: i18n.font_name

<CompactPreset>:
    size_hint: 1, None
    height: dp(26)
    padding_x: 0
    _font_size: sp(12)
    font_name: i18n.font_name
    katrain: app.gui
    text: self.rules_text(i18n._, *self.presets[self.index])
    outline_color: Theme.BUTTON_BORDER_COLOR if root.katrain and self.is_current(root.katrain.compact_rules, root.katrain.compact_komi) else Theme.BUTTON_INACTIVE_COLOR
    on_left_press: root.katrain.compact_select_rules(*self.presets[self.index])

<CompactLayer>:
    size_hint: 1, None
    height: dp(26)
    padding_x: 0
    _font_size: sp(12)
    font_name: i18n.font_name
    katrain: app.gui
    shown: bool(root.katrain) and self.layer in root.katrain.board_overlay
    text: i18n._('overlay:' + self.layer) if self.layer else ''
    on_left_press: root.katrain.overlay_toggle_layer(self.layer)

<CompactPhase>:
    size_hint: 1, None
    height: dp(26)
    padding_x: 0
    _font_size: sp(12)
    font_name: i18n.font_name
    text: i18n._(self.phases[self.index][0])

<CompactBar>:
    orientation: 'vertical'
    size_hint_y: None
    height: self.minimum_height
    spacing: dp(3)
    padding: [dp(3), dp(3), dp(3), 0]
    katrain: app.gui
    status: root.katrain.board_watch_status if root.katrain else ''
    # ボタンは必ずいちばん上。下の文は行数が変わるので、上に置くとボタンの位置が動いてクリックが外れる
    BoxLayout:
        size_hint_y: None
        height: dp(26)
        spacing: dp(3)
        CompactButton:
            text: i18n._('compact:stop') if root.katrain and root.katrain.compact_watching else i18n._('compact:start')
            on_left_press: root.katrain.compact_toggle_watch()
        CompactButton:
            text: i18n._('compact:to-report') if root.katrain and root.katrain.compact_view == 'board' else i18n._('compact:to-board')
            on_left_press: root.katrain.compact_toggle_page()
        CompactButton:
            text: i18n._('compact:full')
            on_left_press: root.katrain.compact_exit()
    # アプリの盤への重ね描き。見えている種類のボタンが明るい
    BoxLayout:
        size_hint_y: None
        height: dp(26)
        spacing: dp(3)
        Label:
            size_hint_x: 0.6
            font_name: i18n.font_name
            font_size: sp(12)
            color: Theme.TEXT_COLOR
            text: i18n._('overlay:label')
        CompactLayer:
            layer: 'territory'
        CompactLayer:
            layer: 'dead'
        CompactLayer:
            layer: 'moves'
    # ルールとコミ（「グラフ＋レポート」だけ。盤のページでは畳んで盤を広く使う）
    BoxLayout:
        size_hint_y: None
        height: dp(26) if root.katrain and root.katrain.compact_view == 'report' else 0
        opacity: 1 if self.height else 0
        disabled: not self.height
        spacing: dp(3)
        CompactPreset:
            index: 0
        CompactPreset:
            index: 1
        CompactPreset:
            index: 2
        CompactButton:
            size_hint_x: 0.4
            text: '-'
            on_left_press: root.katrain.compact_step_komi(-0.5)
        Label:
            size_hint_x: 1
            font_name: i18n.font_name
            font_size: sp(12)
            bold: True
            color: Theme.TEXT_COLOR
            text: root.rules_text(i18n._, root.katrain.compact_rules, root.katrain.compact_komi) if root.katrain else ''
        CompactButton:
            size_hint_x: 0.4
            text: '+'
            on_left_press: root.katrain.compact_step_komi(0.5)
    # 監視の状態と警告。長い警告は省略せず折り返す（小窓ではここが唯一の知らせ）
    Label:
        size_hint_y: None
        height: self.texture_size[1] + dp(6)
        text_size: self.width - dp(8), None
        font_name: i18n.font_name
        font_size: sp(12)
        halign: 'center'
        color: Theme.TSUMEGO_BOOK_BANNER_TEXT_COLOR if root.status else Theme.TEXT_COLOR
        text: cjk_wrap_friendly((root.katrain.board_watch_detail if root.status else '') or root.katrain.compact_note or i18n._('compact:idle')) if root.katrain else ''
        canvas.before:
            Color:
                rgba: Theme.TSUMEGO_BOOK_BANNER_COLORS.get(root.status, Theme.BOX_BACKGROUND_COLOR)
            Rectangle:
                pos: self.pos
                size: self.size
    ShortcutHints:
        halign: 'center'
        font_size: sp(11)
        text: self.hint_text(i18n._, root.katrain.global_hotkeys, root.katrain.compact_view) if root.katrain else ''

<CompactPanel>:
    katrain: app.gui
    orientation: 'vertical'
    graph: graph
    table: table
    strategy: strategy
    canvas.before:
        Color:
            rgba: Theme.BACKGROUND_COLOR
        Rectangle:
            pos: self.pos
            size: self.size
    CompactBar:
    BoxLayout:
        orientation: 'vertical'
        spacing: dp(3)
        padding: dp(3)
        BoxLayout:
            size_hint_y: None
            height: dp(26)
            spacing: dp(3)
            I18NSpinner:
                id: strategy
                size_hint_x: 0.7
                font_size: sp(12)
                value_refs: AI_STRATEGIES_RECOMMENDED_ORDER
                on_select: app.gui.compact_select_strategy(self.selected[1])
            CompactButton:
                size_hint_x: 0.3
                text: i18n._('compact:ai-settings')
                on_left_press: app.gui.compact_open_ai_settings()
        BoxLayout:
            size_hint_y: None
            height: dp(20)
            Label:
                font_name: i18n.font_name
                font_size: sp(14)
                bold: True
                color: Theme.WINRATE_COLOR
                text: root.winrate_text
            Label:
                font_name: i18n.font_name
                font_size: sp(14)
                bold: True
                color: Theme.SCORE_COLOR
                text: root.score_text
        CompactGraph:
            id: graph
            size_hint_y: 0.34
            marker_font_size: min(sp(11), 0.12 * self.height)
        BoxLayout:
            size_hint_y: None
            height: dp(18)
            spacing: dp(6)
            Image:
                source: 'black_circle.png'
                size_hint: None, 1
                width: self.height
            Label:
                font_name: i18n.font_name
                font_size: sp(11)
                text_size: self.size
                halign: 'left'
                valign: 'middle'
                shorten: True
                shorten_from: 'right'
                color: Theme.TEXT_COLOR
                text: root.black_name
            Label:
                font_name: i18n.font_name
                font_size: sp(11)
                text_size: self.size
                halign: 'right'
                valign: 'middle'
                shorten: True
                shorten_from: 'right'
                color: Theme.TEXT_COLOR
                text: root.white_name
            Image:
                source: 'white_circle.png'
                size_hint: None, 1
                width: self.height
        GridLayout:
            id: table
            cols: 3
            size_hint_y: 0.66
            spacing: dp(1)
        # 表の範囲のタブ。上の警告が伸びても動かないように、いちばん下に置く
        BoxLayout:
            size_hint_y: None
            height: dp(26)
            spacing: dp(3)
            CompactPhase:
                index: 0
                selected: root.report_phase == self.index
                on_left_press: root.select_phase(self.index)
            CompactPhase:
                index: 1
                selected: root.report_phase == self.index
                on_left_press: root.select_phase(self.index)
            CompactPhase:
                index: 2
                selected: root.report_phase == self.index
                on_left_press: root.select_phase(self.index)
            CompactPhase:
                index: 3
                selected: root.report_phase == self.index
                on_left_press: root.select_phase(self.index)
""")
