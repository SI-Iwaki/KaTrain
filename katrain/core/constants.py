PROGRAM_NAME = "KaTrain"
VERSION = "1.17.1"
HOMEPAGE = "https://github.com/sanderland/katrain"
CONFIG_MIN_VERSION = "1.17.0"  # keep config files from this version
ANALYSIS_FORMAT_VERSION = "1.0"
DATA_FOLDER = "~/.katrain"


OUTPUT_ERROR = -1
OUTPUT_KATAGO_STDERR = -0.5
OUTPUT_INFO = 0
OUTPUT_DEBUG = 1
OUTPUT_EXTRA_DEBUG = 2

KATAGO_EXCEPTION = "KATAGO-INTERNAL-ERROR"

STATUS_ANALYSIS = 1.0  # same priority for analysis/info
STATUS_INFO = 1.1
STATUS_TEACHING = 2.0
STATUS_ERROR = 1000.0

ADDITIONAL_MOVE_ORDER = 999

PRIORITY_GAME_ANALYSIS = -100
PRIORITY_SWEEP = -10  # sweep is live, but slow, so deprioritize
# 詰碁キャプチャの先読み（白番考慮中に有力応手の子局面で NN キャッシュを温める）。実クエリより
# 必ず下に置く＝キューで追い越されない。実行中の先読みは Game.play が terminate する
PRIORITY_REGION_PREFETCH = -50
# 難解（enigma）の着手後先読み（相手考慮中に有力応手の局面＋その子局面プローブで NN キャッシュを
# 温める）。実クエリ・新規ノード解析より必ず下。残骸は次の generate_move 冒頭が terminate する
PRIORITY_ENIGMA_PONDER = -50
# 盤面監視の応手先読み（NN キャッシュ温め）。実クエリ（新規ノード解析 1000）より下に置き、
# 相手の着手が入ったら terminate される（board_watch spec 追記4）
PRIORITY_BOARD_WATCH_PREFETCH = -50
# 「序盤を速く打つ」で探索を減らした局面の補充（エンジンが空いている間だけ・opening_fast.py）
PRIORITY_OPENING_BACKFILL = -60
PRIORITY_TSUMEGO_SPECULATION = 500  # 手番内投機（温め）: 実クエリ(10_000)・新規ノード解析(1000)より下
PRIORITY_ALTERNATIVES = 100  # extra analysis, live interaction
PRIORITY_EQUALIZE = 100
PRIORITY_EXTRA_ANALYSIS = 100
PRIORITY_DEFAULT = 1000  # new move, high pri
PRIORITY_EXTRA_AI_QUERY = 10_000

PLAYER_HUMAN, PLAYER_AI = "player:human", "player:ai"
PLAYER_TYPES = [PLAYER_HUMAN, PLAYER_AI]

PLAYING_NORMAL, PLAYING_TEACHING = "game:normal", "game:teach"
GAME_TYPES = [PLAYING_NORMAL, PLAYING_TEACHING]

MODE_PLAY, MODE_ANALYZE = "play", "analyze"

AI_DEFAULT = "ai:default"
AI_HANDICAP = "ai:handicap"
AI_SCORELOSS = "ai:scoreloss"
AI_WEIGHTED = "ai:p:weighted"
AI_JIGO = "ai:jigo"
AI_JIGO_9 = "ai:jigo9"
AI_ANTIMIRROR = "ai:antimirror"
AI_POLICY = "ai:policy"
AI_PICK = "ai:p:pick"
AI_LOCAL = "ai:p:local"
AI_TENUKI = "ai:p:tenuki"
AI_INFLUENCE = "ai:p:influence"
AI_TERRITORY = "ai:p:territory"
AI_FIGHTING = "ai:p:fighting"
AI_RANK = "ai:p:rank"
AI_SIMPLE_OWNERSHIP = "ai:simple"
AI_SETTLE_STONES = "ai:settle"
# 詰碁キャプチャ用。通常はプログラムから設定するが、AI_STRATEGIES_RECOMMENDED_ORDER にも入れる。
# GUI の対局者ウィジェットは選択肢に無い player_subtype を保持できず、種別を人間→AIに変えた
# 瞬間にドロップダウンの現在値（ai:default）を KaTrain 側へ書き戻して上書きしてしまうため
# （実測 2026-07-30: 起動後1回目のキャプチャだけ ai:default で着手＝詰碁戦略が丸ごと無効化）
AI_TSUMEGO = "ai:tsumego"
# 詰碁専用 死活ソルバ戦略（スペック 2026-08-01-tsumego-solver-design.md）。ai:tsumego 同様
# GUI 一覧には出さず、キャプチャ経路がプログラムから設定する
AI_TSUMEGO_SOLVER = "ai:tsumego_solver"
AI_HUMAN = "ai:human"
AI_PRO = "ai:pro"
AI_DIVERGE = "ai:diverge_move"
AI_SIEGE = "ai:siege"
AI_HUNT = "ai:hunt"
AI_HUNT_DIVERGE = "ai:hunt_diverge"
# 9路専用「一致率追随」戦略。相手の AI 最善手一致数を上回っている間だけ、
# リード連動の損失予算内で humanPolicy 最大の手へ外す
AI_PARITY_9 = "ai:parity9"
# 9路専用「難解」戦略。損失上限・勝率フロアの内側で「相手の正しい応手が
# 最も見つけにくい手」へ積極的に外し、定跡・手筋の記憶を無効化する
AI_ENIGMA_9 = "ai:enigma9"
# 上記の13路版。実装は Enigma9Strategy を共有し、盤サイズ・設定キー接頭辞・
# 既定値だけ差し替え（ai.py の Enigma13Strategy）
AI_ENIGMA_13 = "ai:enigma13"
# 上記の19路版。同じく Enigma9Strategy のサブクラス（ai.py の Enigma19Strategy）
AI_ENIGMA_19 = "ai:enigma19"
# 難解（13路）の改良版。Enigma13Strategy のサブクラスで、外し候補に「最善手より E を
# min_delta_e 以上多く買うか、vloss が cheap_loss 以下」の ΔE 床を1段足す（ai.py の
# Enigma13PlusStrategy・spec 2026-08-10-enigma9-strategy-design.md 追記12）
AI_ENIGMA_13_PLUS = "ai:enigma13plus"
# 同じ改良版の 9路/19路（ai.py の Enigma9PlusStrategy / Enigma19PlusStrategy＝EnigmaPlusMixin を先置き。
# 既定値は 13路の実測を流用・未校正。spec 追記12-3）
AI_ENIGMA_9_PLUS = "ai:enigma9plus"
AI_ENIGMA_19_PLUS = "ai:enigma19plus"
# 13路専用「擬態」戦略。相手より低い AI 最善手一致率を保ったまま勝つ＝リード連動の支払い上限の内側で
# 人間らしい非最善手か期待値プラスの罠へ外し、ヨセは HumanStyle 9段へ委譲する
# （ai.py の Mimic13Strategy・spec 2026-09-17-mimic13-strategy-design.md）
AI_MIMIC_13 = "ai:mimic13"
# 9/13/19路「韜晦」戦略。勝ちを最優先にしたまま、自分の AI 最善手一致率（終局レポートの値）を絶対目標まで
# 下げる＝ほぼ損失ゼロの外しは常に、損をする外しは一致率が目標超のときだけリードの余剰から払う
# （ai.py の Veil9Strategy / Veil13Strategy / Veil19Strategy・spec 2026-09-23-veil-strategy-design.md）
AI_VEIL_9 = "ai:veil9"
AI_VEIL_13 = "ai:veil13"
AI_VEIL_19 = "ai:veil19"

AI_CONFIG_DEFAULT = AI_RANK

AI_STRATEGIES_ENGINE = [AI_DEFAULT, AI_HANDICAP, AI_SCORELOSS, AI_SIMPLE_OWNERSHIP, AI_JIGO, AI_JIGO_9, AI_PARITY_9, AI_ENIGMA_9, AI_ENIGMA_9_PLUS, AI_ENIGMA_13, AI_ENIGMA_13_PLUS, AI_ENIGMA_19, AI_ENIGMA_19_PLUS, AI_MIMIC_13, AI_VEIL_9, AI_VEIL_13, AI_VEIL_19, AI_ANTIMIRROR]
AI_STRATEGIES_PICK = [AI_PICK, AI_LOCAL, AI_TENUKI, AI_INFLUENCE, AI_TERRITORY, AI_FIGHTING, AI_RANK]
AI_STRATEGIES_POLICY = [AI_WEIGHTED, AI_POLICY] + AI_STRATEGIES_PICK
AI_STRATEGIES = AI_STRATEGIES_ENGINE + AI_STRATEGIES_POLICY + [AI_HUMAN, AI_PRO, AI_DIVERGE, AI_SIEGE, AI_HUNT, AI_HUNT_DIVERGE, AI_TSUMEGO, AI_TSUMEGO_SOLVER]
AI_STRATEGIES_RECOMMENDED_ORDER = [
    AI_DEFAULT,
    AI_HUMAN,
    AI_PRO,
    AI_DIVERGE,
    AI_RANK,
    AI_HANDICAP,
    AI_SIMPLE_OWNERSHIP,
    AI_SCORELOSS,
    AI_POLICY,
    AI_WEIGHTED,
    AI_JIGO,
    AI_JIGO_9,
    AI_PARITY_9,
    AI_ENIGMA_9,
    AI_ENIGMA_9_PLUS,
    AI_ENIGMA_13,
    AI_ENIGMA_13_PLUS,
    AI_ENIGMA_19,
    AI_ENIGMA_19_PLUS,
    AI_MIMIC_13,
    AI_VEIL_9,
    AI_VEIL_13,
    AI_VEIL_19,
    AI_ANTIMIRROR,
    AI_PICK,
    AI_LOCAL,
    AI_TENUKI,
    AI_TERRITORY,
    AI_INFLUENCE,
    AI_FIGHTING,
    AI_SIEGE,
    AI_HUNT,
    AI_HUNT_DIVERGE,
    AI_TSUMEGO,
    AI_TSUMEGO_SOLVER,
]

AI_STRENGTH = {  # dan ranks, backup if model is missing. TODO: remove some?
    AI_DEFAULT: 9,
    AI_ANTIMIRROR: 9,
    AI_POLICY: 5,
    AI_JIGO: float("nan"),
    AI_JIGO_9: float("nan"),
    AI_PARITY_9: float("nan"),
    AI_ENIGMA_9: float("nan"),
    AI_ENIGMA_13: float("nan"),
    AI_ENIGMA_13_PLUS: float("nan"),
    AI_ENIGMA_9_PLUS: float("nan"),
    AI_ENIGMA_19_PLUS: float("nan"),
    AI_ENIGMA_19: float("nan"),
    AI_MIMIC_13: float("nan"),
    AI_VEIL_9: float("nan"),
    AI_VEIL_13: float("nan"),
    AI_VEIL_19: float("nan"),
    AI_SCORELOSS: -4,
    AI_WEIGHTED: -4,
    AI_PICK: -7,
    AI_LOCAL: -4,
    AI_TENUKI: -7,
    AI_INFLUENCE: -7,
    AI_TERRITORY: -7,
    AI_FIGHTING: -4,
    AI_RANK: float("nan"),
    AI_SIMPLE_OWNERSHIP: 2,
    AI_SETTLE_STONES: 2,
    AI_TSUMEGO: float("nan"),
    AI_TSUMEGO_SOLVER: float("nan"),
    AI_HUMAN: float("nan"),
    AI_PRO: float("nan"),
    AI_DIVERGE: float("nan"),
    AI_SIEGE: float("nan"),
    AI_HUNT: float("nan"),
    AI_HUNT_DIVERGE: float("nan"),
}

def _half_steps(lo, hi, extra=()):
    """lo〜hi を 0.5 刻みで並べ、刻みに乗らない既定値(extra)を混ぜた昇順リストを返す。

    スライダーの候補値に既定値が含まれていないと、設定画面を開いただけでつまみが
    別の値へスナップして見える（値そのものは textbox 側で保持される）。
    """
    return sorted({x / 2 for x in range(int(lo * 2), int(hi * 2) + 1)} | set(extra))


# 難解の序盤 HumanStyle 9段委譲（enigma*_opening_humanstyle_moves）: 対局の最初の N 手を 9 段が打つ。0=OFF・1〜30 手
_ENIGMA_OPENING_HUMANSTYLE_MOVES = [(0, "OFF")] + [(n, str(n)) for n in range(1, 31)]

# 難解の序盤の賭け罠（enigma*_gamble_*・spec 2026-09-17-enigma-gamble-design.md）。until_move は盤サイズ別
# （0=OFF・13路の推奨 35 を盤の点数比でスケール）、勝率フロアと ΔE の下限は共通
_ENIGMA_GAMBLE_UNTIL_MOVE = {
    9: [(0, "OFF"), (8, "8"), (10, "10"), (12, "12"), (16, "16"), (20, "20")],
    13: [(0, "OFF"), (20, "20"), (25, "25"), (30, "30"), (35, "35"), (40, "40"), (50, "50")],
    19: [(0, "OFF"), (40, "40"), (50, "50"), (60, "60"), (75, "75"), (90, "90"), (110, "110")],
}
_ENIGMA_GAMBLE_MIN_WINRATE = [(0.25, "25%"), (0.3, "30%"), (0.35, "35%"), (0.4, "40%"), (0.45, "45%")]
_ENIGMA_GAMBLE_MIN_DELTA_E = [0.3, 0.5, 0.7, 1.0, 1.5]

# 難解の捨て身の罠（enigma*_overdraft_*・spec 2026-09-18-enigma-overdraft-design.md）。全盤サイズ共通。
# deficit 0=OFF、answered_max は「応じられた後のリードの上限」（99=MAX＝目標差未満まで）
_ENIGMA_OVERDRAFT_DEFICIT = [(0.0, "OFF"), (1.0, "1.0"), (1.5, "1.5"), (2.0, "2.0"), (2.5, "2.5"), (3.0, "3.0"), (4.0, "4.0"), (5.0, "5.0")]
_ENIGMA_OVERDRAFT_ANSWERED_MAX = [(-1.0, "-1"), (0.0, "0"), (99.0, "MAX")]
_ENIGMA_OVERDRAFT_MIN_FOOLED_LEAD = [1.0, 2.0, 3.0, 5.0, 8.0]
_ENIGMA_OVERDRAFT_PROBES = [4, 6, 8, 12]

# 難解の劣勢演出の罠（enigma*_underdog_*・spec 2026-11-17-enigma-underdog-design.md）。until_move 0=OFF。
# 窓は「序盤〜中盤の中ほど」まで＝ヨセ切替手数（9路 30・13路 75・19路 150）の 4 割〜8 割
_ENIGMA_UNDERDOG_UNTIL_MOVE = {
    9: [(0, "OFF"), (12, "12"), (16, "16"), (20, "20"), (24, "24")],
    13: [(0, "OFF"), (30, "30"), (40, "40"), (50, "50"), (60, "60")],
    19: [(0, "OFF"), (60, "60"), (80, "80"), (100, "100"), (120, "120")],
}
_ENIGMA_UNDERDOG_DEFICIT = [1.0, 1.5, 2.0, 2.5, 3.0]
_ENIGMA_UNDERDOG_PROBES = [4, 6, 8, 10, 12]  # 10 は第3世代 Task C（13路＋のユーザー設定）
# 自然さの床（enigma*_min_own_hp・spec 2026-12-17-enigma-natural-floor-design.md）: 外す先に要る 9段 humanPolicy の下限
_ENIGMA_MIN_OWN_HP = [(0.0, "OFF"), (0.002, "0.2%"), (0.005, "0.5%"), (0.01, "1%"), (0.02, "2%"), (0.05, "5%")]
# 難解＋の点差の許容・接戦の損の重み（enigma*plus_near_margin / enigma*plus_close_cost_weight・
# spec 2026-12-17-enigma-best-reduction-design.md）。どちらも左端が OFF＝従来と同一
_ENIGMA_NEAR_MARGIN = [(0.0, "OFF"), (0.2, "0.2"), (0.3, "0.3"), (0.5, "0.5"), (1.0, "1.0")]
_ENIGMA_CLOSE_COST_WEIGHT = [(1.0, "OFF"), (0.8, "0.8"), (0.7, "0.7"), (0.5, "0.5"), (0.3, "0.3")]
# 難解＋の自然な手への差し替え（enigma*plus_{opening,mid,yose}_natural_loss・natural_min_hp・同 spec §7）。左端が OFF
_ENIGMA_NATURAL_LOSS = [(0.0, "OFF"), (0.3, "0.3"), (0.5, "0.5"), (1.0, "1.0"), (1.5, "1.5")]
_ENIGMA_NATURAL_MIN_HP = [(0.03, "3%"), (0.05, "5%"), (0.1, "10%"), (0.2, "20%")]
# 難解＋の勝勢の差し替え（enigma*plus_winning_natural_lead / _loss・同 spec §8）: 始めるリード（左端が OFF）と許す損
_ENIGMA_WINNING_LEAD = [(0.0, "OFF"), (5.0, "5"), (7.0, "7"), (10.0, "10"), (15.0, "15"), (20.0, "20")]
_ENIGMA_WINNING_LOSS = [(0.5, "0.5"), (1.0, "1.0"), (1.5, "1.5"), (2.0, "2.0"), (3.0, "3.0")]
# 難解＋13/19路の序盤の劣勢（enigma{13,19}plus_opening_deficit_*・spec 2026-12-19-enigma-opening-deficit-design.md）: 窓（左端が OFF）・止める劣勢・許す最大の劣勢
_ENIGMA_DEFICIT_UNTIL_MOVE = [(0, "OFF"), (30, "30"), (40, "40"), (50, "50"), (60, "60"), (80, "80"), (110, "110")]
_ENIGMA_DEFICIT_UNTIL_MOVE_13 = [(0, "OFF"), (20, "20"), (30, "30"), (40, "40"), (50, "50"), (60, "60")]
# 9路（2026-12-22）: 2 目の劣勢で勝率が約 10% まで落ちるので、窓・止める劣勢・許す劣勢・余剰リードの罠の上限は 9路用の小さい値にする
_ENIGMA_DEFICIT_UNTIL_MOVE_9 = [(0, "OFF"), (8, "8"), (12, "12"), (16, "16"), (20, "20"), (24, "24"), (30, "30")]
_ENIGMA_DEFICIT_STOP_9 = [0.0, 0.5, 1.0, 1.5, 2.0, 3.0]
_ENIGMA_DEFICIT_LIMIT_9 = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0]
_ENIGMA_DEFICIT_STOP = [1.0, 2.0, 3.0, 4.0, 5.0, 8.0, 10.0, 15.0, 20.0, 25.0]
_ENIGMA_DEFICIT_LIMIT = [2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 15.0, 20.0, 25.0]
# 難解＋13/19路の終局レポート引き下げ（enigma{13,19}plus_target_accuracy / _surplus_trap_max_loss / _forced_hp_guard）。
# 既定はすべて OFF / 従来値（0 / 0.0 / 0.7）＝従来とビット同一
_ENIGMA_TARGET_ACCURACY = [(0, "OFF"), (35, "35"), (40, "40"), (45, "45"), (50, "50"), (55, "55"), (60, "60")]
_ENIGMA_SURPLUS_TRAP_MAX_LOSS = [(0.0, "OFF"), (6.0, "6"), (8.0, "8"), (10.0, "10"), (12.0, "12"), (15.0, "15")]
_ENIGMA_SURPLUS_TRAP_MAX_LOSS_9 = [(0.0, "OFF"), (2.0, "2"), (3.0, "3"), (4.0, "4"), (6.0, "6"), (8.0, "8"), (10.0, "10")]
_ENIGMA_SURPLUS_TRAP_MAX_LOSS_13 = [(0.0, "OFF"), (4.0, "4"), (6.0, "6"), (8.0, "8"), (10.0, "10"), (12.0, "12"), (15.0, "15")]
# 93% / 95% は第3世代 Task A（spec 2026-12-21-enigma-plus-v3-competitive-lowering-design.md §4.3）で追加
_ENIGMA_FORCED_HP_GUARD = [(0.7, "70%"), (0.8, "80%"), (0.85, "85%"), (0.9, "90%"), (0.93, "93%"), (0.95, "95%")]

# 韜晦（veil*_・spec 2026-09-23-veil-strategy-design.md）の候補値。支払い上限だけ盤サイズ別、他は3盤共通。
# 目標一致率は 15〜50%（15% 未満へは払わない設計）。勝ちの安全条件（reserve・min_winrate）の既定は
# 9/13/19路 3/5/7 目・85%。「攻め」プリセット（測定専用: reserve 3・min_winrate 75%・max_loss 6・
# spend_rate 1.0・dominant_max_loss 3・yose_max_loss 2）も候補値に含める
_VEIL_TARGET_RATE = [(0.15, "15%"), (0.2, "20%"), (0.25, "25%"), (0.3, "30%"), (0.35, "35%"), (0.4, "40%"), (0.45, "45%"), (0.5, "50%")]
_VEIL_RESERVE = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 10.0]
_VEIL_MIN_WINRATE = [(0.5, "50%"), (0.6, "60%"), (0.7, "70%"), (0.75, "75%"), (0.8, "80%"), (0.85, "85%"), (0.9, "90%"), (0.95, "95%")]
_VEIL_FREE_LOSS = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5]
_VEIL_FREE_WR_DROP = [(0.0, "0%"), (0.01, "1%"), (0.02, "2%"), (0.03, "3%"), (0.05, "5%")]
_VEIL_CLOSE_DRIFT_CAP = [(0.0, "OFF"), (0.5, "0.5"), (1.0, "1.0"), (1.5, "1.5"), (2.0, "2.0"), (3.0, "3.0")]
_VEIL_SPEND_RATE = [0.25, 0.5, 0.75, 1.0]
_VEIL_MAX_LOSS = {
    9: [1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0],
    13: [2.0, 3.0, 3.5, 4.0, 4.5, 5.0, 6.0],
    19: [3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
}
_VEIL_YOSE_MAX_LOSS = [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0]
_VEIL_DOMINANT_HP = [(0.6, "60%"), (0.7, "70%"), (0.8, "80%"), (0.9, "90%"), (0.95, "95%"), (1.01, "OFF")]
_VEIL_DOMINANT_MAX_LOSS = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0]
_VEIL_MIN_HUMAN_POLICY = [(0.01, "1%"), (0.02, "2%"), (0.03, "3%"), (0.05, "5%"), (0.1, "10%")]
_VEIL_NATURAL_RATIO = [0.1, 0.2, 0.3, 0.5]
_VEIL_COST_SLACK = [0.0, 0.2, 0.3, 0.5, 1.0]
_VEIL_TRAP_MIN_DELTA_E = [0.3, 0.5, 0.7, 1.0, 1.5]
# 韜晦の失着の層（veil*_blunder_*・spec §13.2）。上限だけ盤サイズ別。mode は 0 OFF / 1 記録のみ（影）/ 2 ON
_VEIL_BLUNDER_MODE = [(0, "OFF"), (1, "LOG"), (2, "ON")]
_VEIL_BLUNDER_MAX_LOSS = {
    9: [4.0, 5.0, 6.0, 8.0],
    13: [8.0, 10.0, 12.0, 15.0],  # 既定の max_loss（loose）が 6.0 なので 6.0 は外す（上限 <= max_loss は関門で止まる）
    19: [8.0, 10.0, 12.0, 15.0, 20.0],
}
_VEIL_BLUNDER_PER_GAME = [1, 2, 3]
_VEIL_BLUNDER_HP_RATIO = [(0.5, "50%"), (0.7, "70%"), (0.8, "80%"), (1.0, "100%")]
# 韜晦の「最善手しか無い手番の外し」層（veil*_forced_*・spec §14.2）。上限だけ盤サイズ別。mode は 0 OFF / 1 記録のみ（影）/ 2 ON
_VEIL_FORCED_MODE = [(0, "OFF"), (1, "LOG"), (2, "ON")]
_VEIL_FORCED_MIN_LEAD = {
    9: [0.5, 1.0, 2.0, 3.0],
    13: [1.0, 2.0, 3.0, 5.0],
    19: [2.0, 3.0, 5.0, 8.0],
}
_VEIL_FORCED_MIN_WINRATE = [(0.6, "60%"), (0.7, "70%"), (0.75, "75%"), (0.8, "80%"), (0.85, "85%")]
_VEIL_FORCED_MAX_LOSS = {
    9: [3.0, 4.0, 5.0, 6.0, 8.0],
    13: [6.0, 8.0, 10.0, 12.0, 15.0],
    19: [8.0, 10.0, 15.0, 20.0],
}
# 韜晦の序盤の研究外し（veil*_open_moves・spec §15.2）。打つ手の番号（両者の通算）がこの値以下の手番を難解＋に任せる。0 = OFF
_VEIL_OPEN_MOVES = {
    9: [(0, "OFF"), (6, "6"), (8, "8"), (10, "10"), (12, "12"), (16, "16"), (20, "20")],
    13: [(0, "OFF"), (12, "12"), (20, "20"), (24, "24"), (30, "30"), (40, "40")],
    19: [(0, "OFF"), (20, "20"), (30, "30"), (40, "40"), (50, "50"), (60, "60")],
}

AI_OPTION_VALUES = {
    "kyu_rank": [(k, f"{k}[strength:kyu]") for k in range(15, 0, -1)]
    + [(k, f"{1-k}[strength:dan]") for k in range(0, -3, -1)],
    "strength": [0, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 1],
    "opening_moves": range(0, 51),
    "pick_override": [0, 0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95, 0.99, 1],
    "lower_bound": [(v, f"{v:.2%}") for v in [0, 0.0001, 0.0005, 0.001, 0.005, 0.01, 0.05]],
    "weaken_fac": [x / 20 for x in range(10, 3 * 20 + 1)],
    "endgame": [x / 100 for x in range(10, 80, 5)],
    "pick_frac": [x / 100 for x in range(0, 101, 5)],
    "pick_n": range(0, 26),
    "stddev": [x / 2 for x in range(21)],
    "line_weight": range(0, 11),
    "threshold": [2, 2.5, 3, 3.5, 4, 4.5],
    "unsettled_power": [x / 2 for x in range(2, 11)],  # 1.0 to 5.0 in 0.5 steps
    "proximity_stddev": [x / 2 for x in range(4, 21)],  # 2.0 to 10.0 in 0.5 steps
    "automatic": "bool",
    "pda": [(x / 10, f"{'W' if x<0 else 'B'}+{abs(x/10):.1f}") for x in range(-30, 31)],
    "max_points_lost": [x / 10 for x in range(51)],
    "settled_weight": [x / 4 for x in range(0, 17)],
    "opponent_fac": [x / 10 for x in range(-20, 11)],
    "min_visits": range(1, 31),
    "attach_penalty": [x / 10 for x in range(-10, 51)],
    "tenuki_penalty": [x / 10 for x in range(-10, 51)],
    "human_kyu_rank": [(k, f"{k}[strength:kyu]") for k in range(20, 0, -1)] +
                  [(k, f"{1-k}[strength:dan]") for k in range(0, -9,-1)],
    "modern_style": "bool",
    "pro_year": range(1800,2024),
    "force_star_opening": "bool",
    "first_impression_deviation": "bool",
    "first_impression_deviation_opening": "bool",
    "first_impression_green_blend": "bool",
    "green_blend_green_ratio": [(0.4, "dev寄り(40/60)"), (0.5, "均等(50/50)"), (0.6, "緑寄り(60/40)")],
    "divergence_power": [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.2, 1.5],
    "diverge_score_filter": [1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 5.0],
    "fighting_mode": [
        ("classic", "[fighting:classic]"),
        ("scoreloss", "[fighting:scoreloss]"),
        ("human", "[fighting:human]"),
        ("complex", "[fighting:complex]"),
    ],
    "fighting_max_loss": [x / 2 for x in range(1, 21)],  # 0.5〜10.0（0.5刻み）
    "force_tengen_opening": "bool",
    "fighting_invasion_bonus": [1.0, 1.5, 2.0, 3.0, 5.0],  # 1.0 to 5.0
    "fighting_contact_boost": [1.0, 1.5, 2.0, 3.0, 5.0],  # 1.0 to 5.0
    "fighting_chaos_relax": [x / 2 for x in range(0, 7)],  # 0.0 to 3.0 in 0.5 steps
    "complexity_cut_boost": [1.0, 1.5, 2.0, 3.0, 5.0],          # 切り点の重みブースト
    "complexity_lead_threshold": [5.0, 10.0, 15.0, 20.0, 25.0, 30.0],  # 緩和解禁リード差（目）
    # complexity の2上限は「無条件帯の上限（fighting_human_*_max_loss）と同じ値まで下げられる」
    # 必要があるので、刻みも範囲もそちらに合わせる（既定 5.6 / 3.3 は刻みの外なので明示的に混ぜる）
    "complexity_base_max_loss": _half_steps(1.0, 10.0, extra=[5.6]),  # 13/19路・互角時も開放する上限（目）
    "complexity_max_loss": _half_steps(1.0, 12.0),  # 13/19路・緩和時の損失上限（目）
    "complexity_sharpness_min": [1.0, 2.0, 3.0, 4.0, 5.0, 7.0, 10.0],  # 鋭さゲート（scoreStdev、要校正）
    # 力戦派 human/complex の悪手フィルタ閾値（9路と13/19路で独立）
    "fighting_human_opening_max_loss": _half_steps(0.5, 6.0, extra=[2.8]),  # 13/19路・序盤
    "fighting_human_max_loss": _half_steps(1.0, 10.0, extra=[5.6]),  # 13/19路・中盤以降
    "fighting_human_opening_max_loss_9": [x / 10 for x in range(1, 21)],  # 9路・序盤（0.1〜2.0）
    "fighting_human_max_loss_9": _half_steps(0.5, 6.0, extra=[3.3]),  # 9路・中盤以降
    "complexity_base_max_loss_9": _half_steps(0.5, 6.0, extra=[3.3]),  # 9路・complex 常時上限
    "complexity_max_loss_9": _half_steps(1.0, 10.0),  # 9路・complex 緩和上限
    "siege_transition_move": list(range(15, 61, 5)),  # 15〜60（5刻み）
    "siege_min_group_size": list(range(3, 11)),  # 3〜10
    "concede_max_loss": [x / 2 for x in range(2, 13)],  # 1.0〜6.0（0.5刻み）
    "siege_max_loss": [x / 2 for x in range(2, 15)],  # 1.0〜7.0（0.5刻み）
    "siege_proximity_stddev": [x / 2 for x in range(4, 13)],  # 2.0〜6.0（0.5刻み）
    "siege_instability_min": [x / 10 for x in range(1, 6)],  # 0.1〜0.5（0.1刻み）
    "hunt_max_loss": [x / 2 for x in range(2, 21)],  # 1.0〜10.0（0.5刻み）
    "hunt_min_group_size": list(range(2, 11)),  # 2〜10
    "hunt_proximity_stddev": [x / 2 for x in range(3, 13)],  # 1.5〜6.0（0.5刻み）
    "hunt_instability_min": [x / 10 for x in range(1, 9)],  # 0.1〜0.8（0.1刻み）
    "hunt_invasion_max_loss": [x / 2 for x in range(4, 25)],  # 2.0〜12.0（0.5刻み）
    "hunt_invasion_min": [x / 20 for x in range(2, 11)],  # 0.1〜0.5（0.05刻み）
    "hunt_invasion_max": [x / 20 for x in range(8, 19)],  # 0.4〜0.9（0.05刻み）
    "hunt_invasion_proximity_stddev": [x / 2 for x in range(4, 17)],  # 2.0〜8.0（0.5刻み）
    "hunt_invasion_temperature": [1.0, 1.5, 2.0, 2.5, 3.0],  # 侵入時の選択温度（高い＝分散）
    "hunt_focus_stddev": [x / 2 for x in range(6, 21)],  # 3.0〜10.0（0.5刻み）
    "hunt_endgame_move": list(range(150, 260, 10)),  # 150〜250（10刻み）
    "hunt_pursue_enabled": "bool",
    "hunt_winning_suppress_enabled": "bool",
    "hunt_dead_stone_avoid_enabled": "bool",
    "hunt_dodge_max_loss": [x / 2 for x in range(1, 7)],  # 0.5〜3.0（0.5刻み）
    "hunt_dodge_top_n": list(range(2, 6)),  # 2〜5
    # ===== JigoStrategy =====
    "target_score_max": [5.0, 10.0, 15.0],
    "max_loss_per_move": [3.0, 3.3, 4.0, 5.6, 7.0],
    "min_human_policy": [(0.005, "0.5%"), (0.01, "1%"), (0.02, "2%"), (0.05, "5%")],
    "jigo_mode": [
        ("natural", "natural"),
        ("maintain", "maintain"),
    ],
    "human_profile": [
        ("rank_5d", "5[strength:dan]"),
        ("rank_7d", "7[strength:dan]"),
        ("rank_9d", "9[strength:dan]"),
    ],
    "jigo_dynamic_rank": "bool",
    "jigo_large_lead_delta": [3.0, 5.0, 7.0, 10.0],
    "jigo_large_lead_max_loss": [6.0, 7.0, 8.0, 9.0, 10.0],
    "jigo_equivalent_epsilon": [0.0, 0.3, 0.5, 1.0],
    "jigo_deception": "bool",
    "jigo_deception_13_phase1_start": [10, 17, 25, 35],
    "jigo_deception_13_phase2_start": [30, 44, 55, 70],
    "jigo_deception_13_phase3_start": [70, 83, 95, 110],
    "jigo_deception_13_phase1_target": [-1.0, -2.0, -3.0, -4.0],
    "jigo_deception_13_phase2_target": [-0.5, -1.0, -1.5, -2.0],
    "jigo_force_sanrensei": "bool",
    "jigo_endgame_humanstyle": "bool",
    "jigo_endgame_move": list(range(120, 210, 10)),  # 120〜200（10刻み・19路用）
    "jigo_endgame_move_13": list(range(55, 95, 5)),  # 55〜90（5刻み・13路用）
    # ===== Jigo9Strategy（9路専用） =====
    "jigo9_phase1_start": [4, 6, 8, 10],
    "jigo9_phase2_start": [12, 16, 20, 24],
    "jigo9_phase3_start": [26, 30, 34, 38],
    "jigo9_phase1_target": [-1.0, -1.5, -2.0, -2.5],
    "jigo9_phase2_target": [-0.5, -1.0, -1.5],
    "jigo9_endgame_move": [22, 26, 30, 34, 38],
    # ===== Parity9Strategy（9路専用・一致率追随） =====
    "parity9_max_loss_per_move": [0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0],
    "parity9_target_rate": [(0.2, "20%"), (0.3, "30%"), (0.4, "40%"), (0.5, "50%"), (0.6, "60%")],
    "parity9_min_winrate": [(0.5, "50%"), (0.6, "60%"), (0.7, "70%"), (0.8, "80%"), (0.9, "90%")],
    "parity9_cost_slack": [0.0, 0.3, 0.5, 1.0, 2.0],
    "parity9_yose_max_loss": [0.0, 0.05, 0.1, 0.2, 0.3, 0.5],
    "parity9_endgame_move": [22, 26, 30, 34, 38],
    "parity9_unsettled_max": [4, 6, 8, 10, 12],
    "parity9_min_human_policy": [(0.0, "0%"), (0.005, "0.5%"), (0.01, "1%"), (0.02, "2%")],
    # ===== Enigma9Strategy（9路専用・難解） =====
    # 上限 1.8 目まで＝互角では「2目以上の損失手は打たない」を候補値レベルで保証する
    "enigma9_max_loss": [0.3, 0.5, 0.8, 1.0, 1.2, 1.5, 1.8],
    # 勝勢時（budget = lead - target > max_loss）だけ解禁される勝負手の損失上限
    "enigma9_large_lead_max_loss": [2.0, 3.0, 4.0, 5.0, 6.0, 8.0],
    "enigma9_min_winrate": [(0.2, "20%"), (0.25, "25%"), (0.3, "30%"), (0.35, "35%"), (0.4, "40%"), (0.5, "50%")],
    "enigma9_net_margin": [0.0, 0.2, 0.3, 0.5, 1.0],
    "enigma9_target_score": [0.0, 1.0, 2.0, 3.0],
    # ON で狙いを「持碁〜2目以内の負け」に差し替え（target_score は無視・内部 target=-1.0 固定）
    "enigma9_aim_jigo": "bool",
    "enigma9_endgame_move": [22, 26, 30, 34, 38],
    "enigma9_unsettled_max": [4, 6, 8, 10, 12],
    # 局所性（spec 2026-08-25-enigma-locality-design.md）: 9路は既定 OFF（問題なし）。GUI/config の
    # キー集合を3クラスで揃える不変条件（TestGuiConfigConsistency）のために露出する
    "enigma9_locality_stddev": [(0.0, "OFF"), (1.5, "1.5"), (2.0, "2.0"), (2.5, "2.5"), (3.0, "3.0")],
    "enigma9_locality_slack": [0.0, 0.2, 0.3, 0.5, 1.0],
    "enigma9_opening_humanstyle_moves": _ENIGMA_OPENING_HUMANSTYLE_MOVES,
    "enigma9_gamble_until_move": _ENIGMA_GAMBLE_UNTIL_MOVE[9],
    "enigma9_gamble_min_winrate": _ENIGMA_GAMBLE_MIN_WINRATE,
    "enigma9_gamble_min_delta_e": _ENIGMA_GAMBLE_MIN_DELTA_E,
    "enigma9_overdraft_deficit": _ENIGMA_OVERDRAFT_DEFICIT,
    "enigma9_overdraft_answered_max": _ENIGMA_OVERDRAFT_ANSWERED_MAX,
    "enigma9_overdraft_min_fooled_lead": _ENIGMA_OVERDRAFT_MIN_FOOLED_LEAD,
    "enigma9_overdraft_probes": _ENIGMA_OVERDRAFT_PROBES,
    "enigma9_underdog_until_move": _ENIGMA_UNDERDOG_UNTIL_MOVE[9],
    "enigma9_underdog_deficit": _ENIGMA_UNDERDOG_DEFICIT,
    "enigma9_underdog_probes": _ENIGMA_UNDERDOG_PROBES,
    "enigma9_min_own_hp": _ENIGMA_MIN_OWN_HP,
    # ===== Enigma9PlusStrategy（9路専用・難解＋）: enigma9 の候補値をそのまま＋ΔE 床・罠探索の3項目 =====
    "enigma9plus_max_loss": [0.3, 0.5, 0.8, 1.0, 1.2, 1.5, 1.8, 2.0],
    "enigma9plus_large_lead_max_loss": [2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0],
    "enigma9plus_min_winrate": [(0.2, "20%"), (0.25, "25%"), (0.3, "30%"), (0.35, "35%"), (0.4, "40%"), (0.5, "50%")],
    "enigma9plus_net_margin": [0.0, 0.2, 0.3, 0.5, 1.0],
    "enigma9plus_target_score": [0.0, 1.0, 2.0, 3.0],
    "enigma9plus_aim_jigo": "bool",
    "enigma9plus_endgame_move": [22, 26, 30, 34, 38],
    "enigma9plus_unsettled_max": [4, 6, 8, 10, 12],
    "enigma9plus_locality_stddev": [(0.0, "OFF"), (1.5, "1.5"), (2.0, "2.0"), (2.5, "2.5"), (3.0, "3.0")],
    "enigma9plus_locality_slack": [0.0, 0.2, 0.3, 0.5, 1.0],
    "enigma9plus_min_delta_e": [(0.0, "OFF"), (0.1, "0.1"), (0.2, "0.2"), (0.3, "0.3"), (0.5, "0.5")],
    "enigma9plus_cheap_loss": [0.0, 0.2, 0.3, 0.5, 1.0],
    "enigma9plus_probe_extra": [0, 2, 4, 6, 8],
    "enigma9plus_opening_humanstyle_moves": _ENIGMA_OPENING_HUMANSTYLE_MOVES,
    "enigma9plus_gamble_until_move": _ENIGMA_GAMBLE_UNTIL_MOVE[9],
    "enigma9plus_gamble_min_winrate": _ENIGMA_GAMBLE_MIN_WINRATE,
    "enigma9plus_gamble_min_delta_e": _ENIGMA_GAMBLE_MIN_DELTA_E,
    "enigma9plus_overdraft_deficit": _ENIGMA_OVERDRAFT_DEFICIT,
    "enigma9plus_overdraft_answered_max": _ENIGMA_OVERDRAFT_ANSWERED_MAX,
    "enigma9plus_overdraft_min_fooled_lead": _ENIGMA_OVERDRAFT_MIN_FOOLED_LEAD,
    "enigma9plus_overdraft_probes": _ENIGMA_OVERDRAFT_PROBES,
    "enigma9plus_underdog_until_move": _ENIGMA_UNDERDOG_UNTIL_MOVE[9],
    "enigma9plus_underdog_deficit": _ENIGMA_UNDERDOG_DEFICIT,
    "enigma9plus_underdog_probes": _ENIGMA_UNDERDOG_PROBES,
    "enigma9plus_min_own_hp": _ENIGMA_MIN_OWN_HP,
    "enigma9plus_near_margin": _ENIGMA_NEAR_MARGIN,
    "enigma9plus_close_cost_weight": _ENIGMA_CLOSE_COST_WEIGHT,
    "enigma9plus_opening_natural_loss": _ENIGMA_NATURAL_LOSS,
    "enigma9plus_mid_natural_loss": _ENIGMA_NATURAL_LOSS,
    "enigma9plus_yose_natural_loss": _ENIGMA_NATURAL_LOSS,
    "enigma9plus_natural_min_hp": _ENIGMA_NATURAL_MIN_HP,
    "enigma9plus_winning_natural_lead": _ENIGMA_WINNING_LEAD,
    "enigma9plus_winning_natural_loss": _ENIGMA_WINNING_LOSS,
    "enigma9plus_opening_deficit_until_move": _ENIGMA_DEFICIT_UNTIL_MOVE_9,
    "enigma9plus_opening_deficit_stop": _ENIGMA_DEFICIT_STOP_9,
    "enigma9plus_opening_deficit_limit": _ENIGMA_DEFICIT_LIMIT_9,
    "enigma9plus_target_accuracy": _ENIGMA_TARGET_ACCURACY,
    "enigma9plus_surplus_trap_max_loss": _ENIGMA_SURPLUS_TRAP_MAX_LOSS_9,
    "enigma9plus_forced_hp_guard": _ENIGMA_FORCED_HP_GUARD,
    # ===== Enigma13Strategy（13路専用・難解） =====
    # 9路の「2目以上の損失手は打たない」は挽回が難しい9路向けの締め方。13路は
    # 悪手フィルタの盤サイズ比（NORMAL 3.3→5.6 ≒ ×1.7）に合わせて天井 3.0 まで開ける
    "enigma13_max_loss": [0.5, 0.8, 1.0, 1.5, 2.0, 2.5, 3.0],
    # 勝勢時（budget = lead - target > max_loss）だけ解禁される勝負手の損失上限
    "enigma13_large_lead_max_loss": [3.0, 4.0, 5.0, 6.0, 8.0, 10.0],
    "enigma13_min_winrate": [(0.2, "20%"), (0.25, "25%"), (0.3, "30%"), (0.35, "35%"), (0.4, "40%"), (0.5, "50%")],
    "enigma13_net_margin": [0.0, 0.2, 0.3, 0.5, 1.0],
    "enigma13_target_score": [0.0, 1.0, 2.0, 3.0, 5.0],
    "enigma13_aim_jigo": "bool",
    "enigma13_endgame_move": [55, 65, 75, 85, 95],
    "enigma13_unsettled_max": [8, 12, 16, 20, 24],
    # 局所性（spec 2026-08-25-enigma-locality-design.md）: own_rare を相手の直前手／KataGo
    # 最善手の近傍で減衰させ、net の同点帯では最も近い手を採る。0 = OFF（従来とビット同一）
    "enigma13_locality_stddev": [(0.0, "OFF"), (2.0, "2.0"), (2.5, "2.5"), (3.0, "3.0"), (4.0, "4.0"), (5.0, "5.0")],
    "enigma13_locality_slack": [0.0, 0.2, 0.3, 0.5, 1.0],
    "enigma13_opening_humanstyle_moves": _ENIGMA_OPENING_HUMANSTYLE_MOVES,
    "enigma13_gamble_until_move": _ENIGMA_GAMBLE_UNTIL_MOVE[13],
    "enigma13_gamble_min_winrate": _ENIGMA_GAMBLE_MIN_WINRATE,
    "enigma13_gamble_min_delta_e": _ENIGMA_GAMBLE_MIN_DELTA_E,
    "enigma13_overdraft_deficit": _ENIGMA_OVERDRAFT_DEFICIT,
    "enigma13_overdraft_answered_max": _ENIGMA_OVERDRAFT_ANSWERED_MAX,
    "enigma13_overdraft_min_fooled_lead": _ENIGMA_OVERDRAFT_MIN_FOOLED_LEAD,
    "enigma13_overdraft_probes": _ENIGMA_OVERDRAFT_PROBES,
    "enigma13_underdog_until_move": _ENIGMA_UNDERDOG_UNTIL_MOVE[13],
    "enigma13_underdog_deficit": _ENIGMA_UNDERDOG_DEFICIT,
    "enigma13_underdog_probes": _ENIGMA_UNDERDOG_PROBES,
    "enigma13_min_own_hp": _ENIGMA_MIN_OWN_HP,
    # ===== Enigma13PlusStrategy（13路専用・難解＋） =====
    # 難解（13路）の10項目をそのまま引き継ぎ（既定値も同じ）、ΔE 床の2項目を足す。
    # min_delta_e 0 = OFF（難解（13路）とビット同一）。既定 0.2/0.3 は 13路7局の実測から
    # （spec 2026-08-10-enigma9-strategy-design.md 追記12）
    # 難解＋13/19路の max_loss は基底（難解）より広い（4/6・6/8/10 は第3世代 Task A で追加。基底のスライダーは変えない）
    "enigma13plus_max_loss": [0.5, 0.8, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 6.0],
    "enigma13plus_large_lead_max_loss": [3.0, 4.0, 5.0, 6.0, 8.0, 10.0],
    "enigma13plus_min_winrate": [(0.2, "20%"), (0.25, "25%"), (0.3, "30%"), (0.35, "35%"), (0.4, "40%"), (0.5, "50%")],
    "enigma13plus_net_margin": [0.0, 0.2, 0.3, 0.5, 1.0],
    "enigma13plus_target_score": [0.0, 1.0, 2.0, 3.0, 5.0],
    "enigma13plus_aim_jigo": "bool",
    "enigma13plus_endgame_move": [55, 65, 75, 85, 95],
    "enigma13plus_unsettled_max": [8, 12, 16, 20, 24],
    "enigma13plus_locality_stddev": [(0.0, "OFF"), (2.0, "2.0"), (2.5, "2.5"), (3.0, "3.0"), (4.0, "4.0"), (5.0, "5.0")],
    "enigma13plus_locality_slack": [0.0, 0.2, 0.3, 0.5, 1.0],
    "enigma13plus_min_delta_e": [(0.0, "OFF"), (0.1, "0.1"), (0.2, "0.2"), (0.3, "0.3"), (0.5, "0.5")],
    "enigma13plus_cheap_loss": [0.0, 0.2, 0.3, 0.5, 1.0],
    # 罠探索の拡張: 安い順 7 手に加えて高い帯から等間隔に足すプローブ数（0=従来の 8 手）
    "enigma13plus_probe_extra": [0, 2, 4, 6, 8],
    "enigma13plus_opening_humanstyle_moves": _ENIGMA_OPENING_HUMANSTYLE_MOVES,
    "enigma13plus_gamble_until_move": _ENIGMA_GAMBLE_UNTIL_MOVE[13],
    "enigma13plus_gamble_min_winrate": _ENIGMA_GAMBLE_MIN_WINRATE,
    "enigma13plus_gamble_min_delta_e": _ENIGMA_GAMBLE_MIN_DELTA_E,
    "enigma13plus_overdraft_deficit": _ENIGMA_OVERDRAFT_DEFICIT,
    "enigma13plus_overdraft_answered_max": _ENIGMA_OVERDRAFT_ANSWERED_MAX,
    "enigma13plus_overdraft_min_fooled_lead": _ENIGMA_OVERDRAFT_MIN_FOOLED_LEAD,
    "enigma13plus_overdraft_probes": _ENIGMA_OVERDRAFT_PROBES,
    "enigma13plus_underdog_until_move": _ENIGMA_UNDERDOG_UNTIL_MOVE[13],
    "enigma13plus_underdog_deficit": _ENIGMA_UNDERDOG_DEFICIT,
    "enigma13plus_underdog_probes": _ENIGMA_UNDERDOG_PROBES,
    "enigma13plus_min_own_hp": _ENIGMA_MIN_OWN_HP,
    "enigma13plus_near_margin": _ENIGMA_NEAR_MARGIN,
    "enigma13plus_close_cost_weight": _ENIGMA_CLOSE_COST_WEIGHT,
    "enigma13plus_opening_natural_loss": _ENIGMA_NATURAL_LOSS,
    "enigma13plus_mid_natural_loss": _ENIGMA_NATURAL_LOSS,
    "enigma13plus_yose_natural_loss": _ENIGMA_NATURAL_LOSS,
    "enigma13plus_natural_min_hp": _ENIGMA_NATURAL_MIN_HP,
    "enigma13plus_winning_natural_lead": _ENIGMA_WINNING_LEAD,
    "enigma13plus_winning_natural_loss": _ENIGMA_WINNING_LOSS,
    "enigma13plus_opening_deficit_until_move": _ENIGMA_DEFICIT_UNTIL_MOVE_13,
    "enigma13plus_opening_deficit_stop": _ENIGMA_DEFICIT_STOP,
    "enigma13plus_opening_deficit_limit": _ENIGMA_DEFICIT_LIMIT,
    "enigma13plus_target_accuracy": _ENIGMA_TARGET_ACCURACY,
    "enigma13plus_surplus_trap_max_loss": _ENIGMA_SURPLUS_TRAP_MAX_LOSS_13,
    "enigma13plus_forced_hp_guard": _ENIGMA_FORCED_HP_GUARD,
    "enigma13plus_yose_behind_max_loss": _ENIGMA_NATURAL_LOSS,
    # ===== Enigma19Strategy（19路専用・難解） =====
    # 悪手フィルタは13路と同じ NORMAL=5.6 だが、19路は挽回機会が多いぶん天井 4.0 まで開ける
    # （5.6=悪手フィルタまでは開けない＝「難解だが悪手ではない」帯に留める）
    "enigma19_max_loss": [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0],
    # 勝勢時（budget = lead - target > max_loss）だけ解禁される勝負手の損失上限
    "enigma19_large_lead_max_loss": [3.0, 4.0, 5.0, 6.0, 8.0, 10.0],
    "enigma19_min_winrate": [(0.2, "20%"), (0.25, "25%"), (0.3, "30%"), (0.35, "35%"), (0.4, "40%"), (0.5, "50%")],
    "enigma19_net_margin": [0.0, 0.2, 0.3, 0.5, 1.0],
    "enigma19_target_score": [0.0, 1.0, 2.0, 3.0, 5.0],
    "enigma19_aim_jigo": "bool",
    "enigma19_endgame_move": [120, 135, 150, 165, 180],
    "enigma19_unsettled_max": [24, 30, 36, 42, 48],
    "enigma19_locality_stddev": [(0.0, "OFF"), (3.0, "3.0"), (4.0, "4.0"), (5.0, "5.0"), (6.0, "6.0"), (7.0, "7.0")],
    "enigma19_locality_slack": [0.0, 0.2, 0.3, 0.5, 1.0],
    "enigma19_opening_humanstyle_moves": _ENIGMA_OPENING_HUMANSTYLE_MOVES,
    "enigma19_gamble_until_move": _ENIGMA_GAMBLE_UNTIL_MOVE[19],
    "enigma19_gamble_min_winrate": _ENIGMA_GAMBLE_MIN_WINRATE,
    "enigma19_gamble_min_delta_e": _ENIGMA_GAMBLE_MIN_DELTA_E,
    "enigma19_overdraft_deficit": _ENIGMA_OVERDRAFT_DEFICIT,
    "enigma19_overdraft_answered_max": _ENIGMA_OVERDRAFT_ANSWERED_MAX,
    "enigma19_overdraft_min_fooled_lead": _ENIGMA_OVERDRAFT_MIN_FOOLED_LEAD,
    "enigma19_overdraft_probes": _ENIGMA_OVERDRAFT_PROBES,
    "enigma19_underdog_until_move": _ENIGMA_UNDERDOG_UNTIL_MOVE[19],
    "enigma19_underdog_deficit": _ENIGMA_UNDERDOG_DEFICIT,
    "enigma19_underdog_probes": _ENIGMA_UNDERDOG_PROBES,
    "enigma19_min_own_hp": _ENIGMA_MIN_OWN_HP,
    # ===== Enigma19PlusStrategy（19路専用・難解＋）: enigma19 の候補値をそのまま＋ΔE 床・罠探索の3項目 =====
    "enigma19plus_max_loss": [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 6.0, 8.0, 10.0],
    "enigma19plus_large_lead_max_loss": [3.0, 4.0, 5.0, 6.0, 8.0, 10.0],
    "enigma19plus_min_winrate": [(0.2, "20%"), (0.25, "25%"), (0.3, "30%"), (0.35, "35%"), (0.4, "40%"), (0.5, "50%")],
    "enigma19plus_net_margin": [0.0, 0.2, 0.3, 0.5, 1.0],
    "enigma19plus_target_score": [0.0, 1.0, 2.0, 3.0, 5.0],
    "enigma19plus_aim_jigo": "bool",
    "enigma19plus_endgame_move": [120, 135, 150, 165, 180],
    "enigma19plus_unsettled_max": [24, 30, 36, 42, 48],
    "enigma19plus_locality_stddev": [(0.0, "OFF"), (3.0, "3.0"), (4.0, "4.0"), (5.0, "5.0"), (6.0, "6.0"), (7.0, "7.0")],
    "enigma19plus_locality_slack": [0.0, 0.2, 0.3, 0.5, 1.0],
    "enigma19plus_min_delta_e": [(0.0, "OFF"), (0.1, "0.1"), (0.2, "0.2"), (0.3, "0.3"), (0.5, "0.5")],
    "enigma19plus_cheap_loss": [0.0, 0.2, 0.3, 0.5, 1.0],
    "enigma19plus_probe_extra": [0, 2, 4, 6, 8],
    "enigma19plus_opening_humanstyle_moves": _ENIGMA_OPENING_HUMANSTYLE_MOVES,
    "enigma19plus_gamble_until_move": _ENIGMA_GAMBLE_UNTIL_MOVE[19],
    "enigma19plus_gamble_min_winrate": _ENIGMA_GAMBLE_MIN_WINRATE,
    "enigma19plus_gamble_min_delta_e": _ENIGMA_GAMBLE_MIN_DELTA_E,
    "enigma19plus_overdraft_deficit": _ENIGMA_OVERDRAFT_DEFICIT,
    "enigma19plus_overdraft_answered_max": _ENIGMA_OVERDRAFT_ANSWERED_MAX,
    "enigma19plus_overdraft_min_fooled_lead": _ENIGMA_OVERDRAFT_MIN_FOOLED_LEAD,
    "enigma19plus_overdraft_probes": _ENIGMA_OVERDRAFT_PROBES,
    "enigma19plus_underdog_until_move": _ENIGMA_UNDERDOG_UNTIL_MOVE[19],
    "enigma19plus_underdog_deficit": _ENIGMA_UNDERDOG_DEFICIT,
    "enigma19plus_underdog_probes": _ENIGMA_UNDERDOG_PROBES,
    "enigma19plus_min_own_hp": _ENIGMA_MIN_OWN_HP,
    "enigma19plus_near_margin": _ENIGMA_NEAR_MARGIN,
    "enigma19plus_close_cost_weight": _ENIGMA_CLOSE_COST_WEIGHT,
    "enigma19plus_opening_natural_loss": _ENIGMA_NATURAL_LOSS,
    "enigma19plus_mid_natural_loss": _ENIGMA_NATURAL_LOSS,
    "enigma19plus_yose_natural_loss": _ENIGMA_NATURAL_LOSS,
    "enigma19plus_natural_min_hp": _ENIGMA_NATURAL_MIN_HP,
    "enigma19plus_winning_natural_lead": _ENIGMA_WINNING_LEAD,
    "enigma19plus_winning_natural_loss": _ENIGMA_WINNING_LOSS,
    "enigma19plus_opening_deficit_until_move": _ENIGMA_DEFICIT_UNTIL_MOVE,
    "enigma19plus_opening_deficit_stop": _ENIGMA_DEFICIT_STOP,
    "enigma19plus_opening_deficit_limit": _ENIGMA_DEFICIT_LIMIT,
    "enigma19plus_opening_fast_moves": [(0, "OFF")] + [(m, str(m)) for m in (6, 8, 10, 12, 16, 20, 30)],
    "enigma19plus_target_accuracy": _ENIGMA_TARGET_ACCURACY,
    "enigma19plus_surplus_trap_max_loss": _ENIGMA_SURPLUS_TRAP_MAX_LOSS,
    "enigma19plus_forced_hp_guard": _ENIGMA_FORCED_HP_GUARD,
    # ===== Mimic13Strategy（13路専用・擬態）spec 2026-09-17-mimic13-strategy-design.md =====
    # 相手より低い一致率で勝つ。price = vloss − ΔE をリード連動の λ で買う
    "mimic13_max_loss": [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0],
    "mimic13_reserve": [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 7.0, 10.0],
    "mimic13_spend_rate": [0.1, 0.25, 0.5, 1.0],
    "mimic13_free_loss": [0.0, 0.1, 0.2, 0.3, 0.5],
    "mimic13_min_winrate": [(0.3, "30%"), (0.35, "35%"), (0.4, "40%"), (0.45, "45%"), (0.5, "50%")],
    "mimic13_dominant_hp": [(0.6, "60%"), (0.7, "70%"), (0.8, "80%"), (0.9, "90%"), (0.95, "95%")],
    "mimic13_min_human_policy": [(0.01, "1%"), (0.02, "2%"), (0.03, "3%"), (0.05, "5%"), (0.1, "10%")],
    "mimic13_natural_ratio": [0.1, 0.2, 0.3, 0.5],
    # 99 = OFF（罠の「人間らしさ免除」を使わない）
    "mimic13_trap_min_delta_e": [(0.3, "0.3"), (0.5, "0.5"), (1.0, "1.0"), (1.5, "1.5"), (99.0, "OFF")],
    "mimic13_cost_slack": [0.0, 0.2, 0.3, 0.5, 1.0],
    "mimic13_probe_extra": [0, 2, 4, 6],
    # 85 = HumanStyle 自身の終局閾値 ceil(0.5×169)。それ未満だと委譲先が hp 重みのランダム選択になる
    "mimic13_endgame_move": [65, 75, 85, 95, 105],
    "mimic13_unsettled_max": [8, 12, 16, 20, 24],
    # ===== Veil9/13/19Strategy（韜晦）spec 2026-09-23-veil-strategy-design.md =====
    "veil9_target_rate": _VEIL_TARGET_RATE,
    "veil9_reserve": _VEIL_RESERVE,
    "veil9_min_winrate": _VEIL_MIN_WINRATE,
    "veil9_free_loss": _VEIL_FREE_LOSS,
    "veil9_free_wr_drop": _VEIL_FREE_WR_DROP,
    "veil9_close_drift_cap": _VEIL_CLOSE_DRIFT_CAP,
    "veil9_spend_rate": _VEIL_SPEND_RATE,
    "veil9_max_loss": _VEIL_MAX_LOSS[9],
    "veil9_yose_max_loss": _VEIL_YOSE_MAX_LOSS,
    "veil9_dominant_hp": _VEIL_DOMINANT_HP,
    "veil9_dominant_max_loss": _VEIL_DOMINANT_MAX_LOSS,
    "veil9_min_human_policy": _VEIL_MIN_HUMAN_POLICY,
    "veil9_natural_ratio": _VEIL_NATURAL_RATIO,
    "veil9_cost_slack": _VEIL_COST_SLACK,
    "veil9_trap_mode": "bool",
    "veil9_trap_min_delta_e": _VEIL_TRAP_MIN_DELTA_E,
    "veil9_blunder_mode": _VEIL_BLUNDER_MODE,
    "veil9_blunder_max_loss": _VEIL_BLUNDER_MAX_LOSS[9],
    "veil9_blunder_per_game": _VEIL_BLUNDER_PER_GAME,
    "veil9_blunder_hp_ratio": _VEIL_BLUNDER_HP_RATIO,
    "veil9_forced_mode": _VEIL_FORCED_MODE,
    "veil9_forced_min_lead": _VEIL_FORCED_MIN_LEAD[9],
    "veil9_forced_min_winrate": _VEIL_FORCED_MIN_WINRATE,
    "veil9_forced_max_loss": _VEIL_FORCED_MAX_LOSS[9],
    "veil9_open_moves": _VEIL_OPEN_MOVES[9],
    "veil13_target_rate": _VEIL_TARGET_RATE,
    "veil13_reserve": _VEIL_RESERVE,
    "veil13_min_winrate": _VEIL_MIN_WINRATE,
    "veil13_free_loss": _VEIL_FREE_LOSS,
    "veil13_free_wr_drop": _VEIL_FREE_WR_DROP,
    "veil13_close_drift_cap": _VEIL_CLOSE_DRIFT_CAP,
    "veil13_spend_rate": _VEIL_SPEND_RATE,
    "veil13_max_loss": _VEIL_MAX_LOSS[13],
    "veil13_yose_max_loss": _VEIL_YOSE_MAX_LOSS,
    "veil13_dominant_hp": _VEIL_DOMINANT_HP,
    "veil13_dominant_max_loss": _VEIL_DOMINANT_MAX_LOSS,
    "veil13_min_human_policy": _VEIL_MIN_HUMAN_POLICY,
    "veil13_natural_ratio": _VEIL_NATURAL_RATIO,
    "veil13_cost_slack": _VEIL_COST_SLACK,
    "veil13_trap_mode": "bool",
    "veil13_trap_min_delta_e": _VEIL_TRAP_MIN_DELTA_E,
    "veil13_blunder_mode": _VEIL_BLUNDER_MODE,
    "veil13_blunder_max_loss": _VEIL_BLUNDER_MAX_LOSS[13],
    "veil13_blunder_per_game": _VEIL_BLUNDER_PER_GAME,
    "veil13_blunder_hp_ratio": _VEIL_BLUNDER_HP_RATIO,
    "veil13_forced_mode": _VEIL_FORCED_MODE,
    "veil13_forced_min_lead": _VEIL_FORCED_MIN_LEAD[13],
    "veil13_forced_min_winrate": _VEIL_FORCED_MIN_WINRATE,
    "veil13_forced_max_loss": _VEIL_FORCED_MAX_LOSS[13],
    "veil13_open_moves": _VEIL_OPEN_MOVES[13],
    "veil19_target_rate": _VEIL_TARGET_RATE,
    "veil19_reserve": _VEIL_RESERVE,
    "veil19_min_winrate": _VEIL_MIN_WINRATE,
    "veil19_free_loss": _VEIL_FREE_LOSS,
    "veil19_free_wr_drop": _VEIL_FREE_WR_DROP,
    "veil19_close_drift_cap": _VEIL_CLOSE_DRIFT_CAP,
    "veil19_spend_rate": _VEIL_SPEND_RATE,
    "veil19_max_loss": _VEIL_MAX_LOSS[19],
    "veil19_yose_max_loss": _VEIL_YOSE_MAX_LOSS,
    "veil19_dominant_hp": _VEIL_DOMINANT_HP,
    "veil19_dominant_max_loss": _VEIL_DOMINANT_MAX_LOSS,
    "veil19_min_human_policy": _VEIL_MIN_HUMAN_POLICY,
    "veil19_natural_ratio": _VEIL_NATURAL_RATIO,
    "veil19_cost_slack": _VEIL_COST_SLACK,
    "veil19_trap_mode": "bool",
    "veil19_trap_min_delta_e": _VEIL_TRAP_MIN_DELTA_E,
    "veil19_blunder_mode": _VEIL_BLUNDER_MODE,
    "veil19_blunder_max_loss": _VEIL_BLUNDER_MAX_LOSS[19],
    "veil19_blunder_per_game": _VEIL_BLUNDER_PER_GAME,
    "veil19_blunder_hp_ratio": _VEIL_BLUNDER_HP_RATIO,
    "veil19_forced_mode": _VEIL_FORCED_MODE,
    "veil19_forced_min_lead": _VEIL_FORCED_MIN_LEAD[19],
    "veil19_forced_min_winrate": _VEIL_FORCED_MIN_WINRATE,
    "veil19_forced_max_loss": _VEIL_FORCED_MAX_LOSS[19],
    "veil19_open_moves": _VEIL_OPEN_MOVES[19],
    # ===== TsumegoOwnershipStrategy（ai:tsumego）の ON/OFF 項目: チェックボックスで出す =====
    "gain_verify": "bool",
    "ko_win_assumption": "bool",
    "promotion_dominant_requires_success": "bool",
    "tie_ko_screen": "bool",
}

# AI設定画面の表示順（関連オプションをグループ化）
AI_OPTION_ORDER = {
    "human_kyu_rank": 0,
    "modern_style": 10,
    "force_star_opening": 11,
    "first_impression_deviation": 30,
    "first_impression_deviation_opening": 31,
    "first_impression_green_blend": 32,
    "green_blend_green_ratio": 33,
    "divergence_power": 0,
    "diverge_score_filter": 1,
    "fighting_mode": 0,
    "fighting_max_loss": 1,
    "force_tengen_opening": 2,
    "fighting_invasion_bonus": 3,
    "fighting_contact_boost": 4,
    "fighting_chaos_relax": 5,
    "complexity_cut_boost": 6,
    "complexity_lead_threshold": 7,
    "complexity_base_max_loss": 8,
    "complexity_max_loss": 9,
    "complexity_sharpness_min": 10,
    "fighting_human_opening_max_loss": 11,
    "fighting_human_max_loss": 12,
    "fighting_human_opening_max_loss_9": 13,
    "fighting_human_max_loss_9": 14,
    "complexity_base_max_loss_9": 15,
    "complexity_max_loss_9": 16,
    "pick_override": 10,
    "pick_n": 11,
    "pick_frac": 12,
    "endgame": 13,
    "unsettled_power": 20,
    "proximity_stddev": 21,
    "siege_transition_move": 0,
    "siege_min_group_size": 1,
    "concede_max_loss": 10,
    "siege_max_loss": 11,
    "siege_proximity_stddev": 20,
    "siege_instability_min": 21,
    "hunt_max_loss": 0,
    "hunt_min_group_size": 1,
    "hunt_proximity_stddev": 10,
    "hunt_instability_min": 11,
    "hunt_invasion_max_loss": 20,
    "hunt_invasion_min": 21,
    "hunt_invasion_max": 22,
    "hunt_invasion_proximity_stddev": 23,
    "hunt_invasion_temperature": 24,
    "hunt_focus_stddev": 25,
    "hunt_endgame_move": 26,
    "hunt_pursue_enabled": 27,
    "hunt_winning_suppress_enabled": 28,
    "hunt_dead_stone_avoid_enabled": 29,
    "hunt_dodge_max_loss": 0,
    "hunt_dodge_top_n": 1,
    "target_score": 0,
    "target_score_max": 1,
    "max_loss_per_move": 2,
    "min_human_policy": 3,
    "jigo_mode": 4,
    "human_profile": 5,
    "jigo_dynamic_rank": 6,
    "jigo_large_lead_delta": 7,
    "jigo_large_lead_max_loss": 8,
    "jigo_equivalent_epsilon": 9,
    "jigo_deception": 10,
    "jigo_deception_13_phase1_start": 11,
    "jigo_deception_13_phase2_start": 12,
    "jigo_deception_13_phase3_start": 13,
    "jigo_deception_13_phase1_target": 14,
    "jigo_deception_13_phase2_target": 15,
    "jigo_force_sanrensei": 16,
    "jigo_endgame_humanstyle": 17,
    "jigo_endgame_move": 18,
    "jigo_endgame_move_13": 19,
    "jigo9_phase1_start": 11,
    "jigo9_phase2_start": 12,
    "jigo9_phase3_start": 13,
    "jigo9_phase1_target": 14,
    "jigo9_phase2_target": 15,
    "jigo9_endgame_move": 18,
    "parity9_target_rate": 0,
    "parity9_min_winrate": 1,
    "parity9_max_loss_per_move": 2,
    "parity9_cost_slack": 3,
    "parity9_endgame_move": 4,
    "parity9_unsettled_max": 5,
    "parity9_yose_max_loss": 6,
    "parity9_min_human_policy": 7,
    "enigma9_max_loss": 0,
    "enigma9_large_lead_max_loss": 1,
    "enigma9_min_winrate": 2,
    "enigma9_net_margin": 3,
    "enigma9_target_score": 4,
    "enigma9_aim_jigo": 5,
    "enigma9_endgame_move": 6,
    "enigma9_unsettled_max": 7,
    "enigma9_locality_stddev": 8,
    "enigma9_locality_slack": 9,
    "enigma9_opening_humanstyle_moves": 13,
    "enigma9_gamble_until_move": 14,
    "enigma9_gamble_min_winrate": 15,
    "enigma9_gamble_min_delta_e": 16,
    "enigma9_overdraft_deficit": 17,
    "enigma9_overdraft_answered_max": 18,
    "enigma9_overdraft_min_fooled_lead": 19,
    "enigma9_overdraft_probes": 20,
    "enigma9_underdog_until_move": 21,
    "enigma9_underdog_deficit": 22,
    "enigma9_underdog_probes": 23,
    "enigma9_min_own_hp": 24,
    "enigma9plus_max_loss": 0,
    "enigma9plus_large_lead_max_loss": 1,
    "enigma9plus_min_winrate": 2,
    "enigma9plus_net_margin": 3,
    "enigma9plus_target_score": 4,
    "enigma9plus_aim_jigo": 5,
    "enigma9plus_endgame_move": 6,
    "enigma9plus_unsettled_max": 7,
    "enigma9plus_locality_stddev": 8,
    "enigma9plus_locality_slack": 9,
    "enigma9plus_min_delta_e": 10,
    "enigma9plus_cheap_loss": 11,
    "enigma9plus_probe_extra": 12,
    "enigma9plus_opening_humanstyle_moves": 13,
    "enigma9plus_gamble_until_move": 14,
    "enigma9plus_gamble_min_winrate": 15,
    "enigma9plus_gamble_min_delta_e": 16,
    "enigma9plus_overdraft_deficit": 17,
    "enigma9plus_overdraft_answered_max": 18,
    "enigma9plus_overdraft_min_fooled_lead": 19,
    "enigma9plus_overdraft_probes": 20,
    "enigma9plus_underdog_until_move": 21,
    "enigma9plus_underdog_deficit": 22,
    "enigma9plus_underdog_probes": 23,
    "enigma9plus_min_own_hp": 24,
    "enigma9plus_near_margin": 25,
    "enigma9plus_close_cost_weight": 26,
    "enigma9plus_opening_natural_loss": 27,
    "enigma9plus_mid_natural_loss": 28,
    "enigma9plus_yose_natural_loss": 29,
    "enigma9plus_natural_min_hp": 30,
    "enigma9plus_winning_natural_lead": 31,
    "enigma9plus_winning_natural_loss": 32,
    "enigma9plus_opening_deficit_until_move": 33,
    "enigma9plus_opening_deficit_stop": 34,
    "enigma9plus_opening_deficit_limit": 35,
    "enigma9plus_target_accuracy": 36,
    "enigma9plus_surplus_trap_max_loss": 37,
    "enigma9plus_forced_hp_guard": 38,
    "enigma13_max_loss": 0,
    "enigma13_large_lead_max_loss": 1,
    "enigma13_min_winrate": 2,
    "enigma13_net_margin": 3,
    "enigma13_target_score": 4,
    "enigma13_aim_jigo": 5,
    "enigma13_endgame_move": 6,
    "enigma13_unsettled_max": 7,
    "enigma13_locality_stddev": 8,
    "enigma13_locality_slack": 9,
    "enigma13_opening_humanstyle_moves": 13,
    "enigma13_gamble_until_move": 14,
    "enigma13_gamble_min_winrate": 15,
    "enigma13_gamble_min_delta_e": 16,
    "enigma13_overdraft_deficit": 17,
    "enigma13_overdraft_answered_max": 18,
    "enigma13_overdraft_min_fooled_lead": 19,
    "enigma13_overdraft_probes": 20,
    "enigma13_underdog_until_move": 21,
    "enigma13_underdog_deficit": 22,
    "enigma13_underdog_probes": 23,
    "enigma13_min_own_hp": 24,
    "enigma13plus_max_loss": 0,
    "enigma13plus_large_lead_max_loss": 1,
    "enigma13plus_min_winrate": 2,
    "enigma13plus_net_margin": 3,
    "enigma13plus_target_score": 4,
    "enigma13plus_aim_jigo": 5,
    "enigma13plus_endgame_move": 6,
    "enigma13plus_unsettled_max": 7,
    "enigma13plus_locality_stddev": 8,
    "enigma13plus_locality_slack": 9,
    "enigma13plus_min_delta_e": 10,
    "enigma13plus_cheap_loss": 11,
    "enigma13plus_probe_extra": 12,
    "enigma13plus_opening_humanstyle_moves": 13,
    "enigma13plus_gamble_until_move": 14,
    "enigma13plus_gamble_min_winrate": 15,
    "enigma13plus_gamble_min_delta_e": 16,
    "enigma13plus_overdraft_deficit": 17,
    "enigma13plus_overdraft_answered_max": 18,
    "enigma13plus_overdraft_min_fooled_lead": 19,
    "enigma13plus_overdraft_probes": 20,
    "enigma13plus_underdog_until_move": 21,
    "enigma13plus_underdog_deficit": 22,
    "enigma13plus_underdog_probes": 23,
    "enigma13plus_min_own_hp": 24,
    "enigma13plus_near_margin": 25,
    "enigma13plus_close_cost_weight": 26,
    "enigma13plus_opening_natural_loss": 27,
    "enigma13plus_mid_natural_loss": 28,
    "enigma13plus_yose_natural_loss": 29,
    "enigma13plus_natural_min_hp": 30,
    "enigma13plus_winning_natural_lead": 31,
    "enigma13plus_winning_natural_loss": 32,
    "enigma13plus_opening_deficit_until_move": 33,
    "enigma13plus_opening_deficit_stop": 34,
    "enigma13plus_opening_deficit_limit": 35,
    "enigma13plus_target_accuracy": 36,
    "enigma13plus_surplus_trap_max_loss": 37,
    "enigma13plus_forced_hp_guard": 38,
    "enigma13plus_yose_behind_max_loss": 39,
    "enigma19_max_loss": 0,
    "enigma19_large_lead_max_loss": 1,
    "enigma19_min_winrate": 2,
    "enigma19_net_margin": 3,
    "enigma19_target_score": 4,
    "enigma19_aim_jigo": 5,
    "enigma19_endgame_move": 6,
    "enigma19_unsettled_max": 7,
    "enigma19_locality_stddev": 8,
    "enigma19_locality_slack": 9,
    "enigma19_opening_humanstyle_moves": 13,
    "enigma19_gamble_until_move": 14,
    "enigma19_gamble_min_winrate": 15,
    "enigma19_gamble_min_delta_e": 16,
    "enigma19_overdraft_deficit": 17,
    "enigma19_overdraft_answered_max": 18,
    "enigma19_overdraft_min_fooled_lead": 19,
    "enigma19_overdraft_probes": 20,
    "enigma19_underdog_until_move": 21,
    "enigma19_underdog_deficit": 22,
    "enigma19_underdog_probes": 23,
    "enigma19_min_own_hp": 24,
    "enigma19plus_max_loss": 0,
    "enigma19plus_large_lead_max_loss": 1,
    "enigma19plus_min_winrate": 2,
    "enigma19plus_net_margin": 3,
    "enigma19plus_target_score": 4,
    "enigma19plus_aim_jigo": 5,
    "enigma19plus_endgame_move": 6,
    "enigma19plus_unsettled_max": 7,
    "enigma19plus_locality_stddev": 8,
    "enigma19plus_locality_slack": 9,
    "enigma19plus_min_delta_e": 10,
    "enigma19plus_cheap_loss": 11,
    "enigma19plus_probe_extra": 12,
    "enigma19plus_opening_humanstyle_moves": 13,
    "enigma19plus_gamble_until_move": 14,
    "enigma19plus_gamble_min_winrate": 15,
    "enigma19plus_gamble_min_delta_e": 16,
    "enigma19plus_overdraft_deficit": 17,
    "enigma19plus_overdraft_answered_max": 18,
    "enigma19plus_overdraft_min_fooled_lead": 19,
    "enigma19plus_overdraft_probes": 20,
    "enigma19plus_underdog_until_move": 21,
    "enigma19plus_underdog_deficit": 22,
    "enigma19plus_underdog_probes": 23,
    "enigma19plus_min_own_hp": 24,
    "enigma19plus_near_margin": 25,
    "enigma19plus_close_cost_weight": 26,
    "enigma19plus_opening_natural_loss": 27,
    "enigma19plus_mid_natural_loss": 28,
    "enigma19plus_yose_natural_loss": 29,
    "enigma19plus_natural_min_hp": 30,
    "enigma19plus_winning_natural_lead": 31,
    "enigma19plus_winning_natural_loss": 32,
    "enigma19plus_opening_deficit_until_move": 33,
    "enigma19plus_opening_deficit_stop": 34,
    "enigma19plus_opening_deficit_limit": 35,
    "enigma19plus_opening_fast_moves": 36,
    "enigma19plus_target_accuracy": 37,
    "enigma19plus_surplus_trap_max_loss": 38,
    "enigma19plus_forced_hp_guard": 39,
    "mimic13_max_loss": 0,
    "mimic13_reserve": 1,
    "mimic13_spend_rate": 2,
    "mimic13_free_loss": 3,
    "mimic13_min_winrate": 4,
    "mimic13_dominant_hp": 5,
    "mimic13_min_human_policy": 6,
    "mimic13_natural_ratio": 7,
    "mimic13_trap_min_delta_e": 8,
    "mimic13_cost_slack": 9,
    "mimic13_probe_extra": 10,
    "mimic13_endgame_move": 11,
    "mimic13_unsettled_max": 12,
    "veil9_target_rate": 0,
    "veil9_reserve": 1,
    "veil9_min_winrate": 2,
    "veil9_free_loss": 3,
    "veil9_free_wr_drop": 4,
    "veil9_close_drift_cap": 5,
    "veil9_spend_rate": 6,
    "veil9_max_loss": 7,
    "veil9_yose_max_loss": 8,
    "veil9_dominant_hp": 9,
    "veil9_dominant_max_loss": 10,
    "veil9_min_human_policy": 11,
    "veil9_natural_ratio": 12,
    "veil9_cost_slack": 13,
    "veil9_trap_mode": 14,
    "veil9_trap_min_delta_e": 15,
    "veil9_blunder_mode": 16,
    "veil9_blunder_max_loss": 17,
    "veil9_blunder_per_game": 18,
    "veil9_blunder_hp_ratio": 19,
    "veil9_forced_mode": 20,
    "veil9_forced_min_lead": 21,
    "veil9_forced_min_winrate": 22,
    "veil9_forced_max_loss": 23,
    "veil9_open_moves": 24,
    "veil13_target_rate": 0,
    "veil13_reserve": 1,
    "veil13_min_winrate": 2,
    "veil13_free_loss": 3,
    "veil13_free_wr_drop": 4,
    "veil13_close_drift_cap": 5,
    "veil13_spend_rate": 6,
    "veil13_max_loss": 7,
    "veil13_yose_max_loss": 8,
    "veil13_dominant_hp": 9,
    "veil13_dominant_max_loss": 10,
    "veil13_min_human_policy": 11,
    "veil13_natural_ratio": 12,
    "veil13_cost_slack": 13,
    "veil13_trap_mode": 14,
    "veil13_trap_min_delta_e": 15,
    "veil13_blunder_mode": 16,
    "veil13_blunder_max_loss": 17,
    "veil13_blunder_per_game": 18,
    "veil13_blunder_hp_ratio": 19,
    "veil13_forced_mode": 20,
    "veil13_forced_min_lead": 21,
    "veil13_forced_min_winrate": 22,
    "veil13_forced_max_loss": 23,
    "veil13_open_moves": 24,
    "veil19_target_rate": 0,
    "veil19_reserve": 1,
    "veil19_min_winrate": 2,
    "veil19_free_loss": 3,
    "veil19_free_wr_drop": 4,
    "veil19_close_drift_cap": 5,
    "veil19_spend_rate": 6,
    "veil19_max_loss": 7,
    "veil19_yose_max_loss": 8,
    "veil19_dominant_hp": 9,
    "veil19_dominant_max_loss": 10,
    "veil19_min_human_policy": 11,
    "veil19_natural_ratio": 12,
    "veil19_cost_slack": 13,
    "veil19_trap_mode": 14,
    "veil19_trap_min_delta_e": 15,
    "veil19_blunder_mode": 16,
    "veil19_blunder_max_loss": 17,
    "veil19_blunder_per_game": 18,
    "veil19_blunder_hp_ratio": 19,
    "veil19_forced_mode": 20,
    "veil19_forced_min_lead": 21,
    "veil19_forced_min_winrate": 22,
    "veil19_forced_max_loss": 23,
    "veil19_open_moves": 24,
}

AI_KEY_PROPERTIES = {
    "kyu_rank",
    "strength",
    "weaken_fac",
    "pick_frac",
    "pick_n",
    "automatic",
    "max_points_lost",
    "min_visits",
    "fighting_mode",
    "fighting_max_loss",
    "fighting_invasion_bonus",
    "fighting_contact_boost",
    "fighting_chaos_relax",
}


CALIBRATED_RANK_ELO = [
    (-21.679482223451032, 18),
    (42.60243194422105, 17),
    (106.88434611189314, 16),
    (171.16626027956522, 15),
    (235.44817444723742, 14),
    (299.7300886149095, 13),
    (364.0120027825817, 12),
    (428.2939169502538, 11),
    (492.5758311179259, 10),
    (556.8577452855981, 9),
    (621.1396594532702, 8),
    (685.4215736209424, 7),
    (749.7034877886144, 6),
    (813.9854019562865, 5),
    (878.2673161239586, 4),
    (942.5492302916308, 3),
    (1006.8311444593029, 2),
    (1071.113058626975, 1),
    (1135.3949727946472, 0),
    (1199.6768869623193, -1),
    (1263.9588011299913, -2),
    (1700, -4),
]


AI_WEIGHTED_ELO = [
    (0.5, 1591.5718897531551),
    (1.0, 1269.9896556526198),
    (1.25, 1042.25179764667),
    (1.5, 848.9410084463602),
    (1.75, 630.1483212024823),
    (2, 575.3637091858013),
    (2.5, 410.9747543504796),
    (3.0, 219.8667371799533),
]

AI_SCORELOSS_ELO = [
    (0.0, 539),
    (0.05, 625),
    (0.1, 859),
    (0.2, 1035),
    (0.3, 1201),
    (0.4, 1299),
    (0.5, 1346),
    (0.75, 1374),
    (1.0, 1386),
]


AI_LOCAL_ELO_GRID = [
    [0.0, 0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0],
    [0, 5, 10, 15, 25, 50],
    [
        [-204.0, 791.0, 1154.0, 1372.0, 1402.0, 1473.0, 1700.0, 1700.0],
        [174.0, 1094.0, 1191.0, 1384.0, 1435.0, 1522.0, 1700.0, 1700.0],
        [619.0, 1155.0, 1323.0, 1390.0, 1450.0, 1558.0, 1700.0, 1700.0],
        [975.0, 1289.0, 1332.0, 1401.0, 1461.0, 1575.0, 1700.0, 1700.0],
        [1344.0, 1348.0, 1358.0, 1467.0, 1477.0, 1616.0, 1700.0, 1700.0],
        [1425.0, 1474.0, 1489.0, 1524.0, 1571.0, 1700.0, 1700.0, 1700.0],
    ],
]
AI_TENUKI_ELO_GRID = [
    [0.0, 0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0],
    [0, 5, 10, 15, 25, 50],
    [
        [47.0, 335.0, 530.0, 678.0, 830.0, 1070.0, 1376.0, 1700.0],
        [99.0, 469.0, 546.0, 707.0, 855.0, 1090.0, 1413.0, 1700.0],
        [327.0, 513.0, 605.0, 745.0, 875.0, 1110.0, 1424.0, 1700.0],
        [429.0, 519.0, 620.0, 754.0, 900.0, 1130.0, 1435.0, 1700.0],
        [492.0, 607.0, 682.0, 797.0, 1000.0, 1208.0, 1454.0, 1700.0],
        [778.0, 830.0, 909.0, 949.0, 1169.0, 1461.0, 1483.0, 1700.0],
    ],
]
AI_TERRITORY_ELO_GRID = [
    [0.0, 0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0],
    [0, 5, 10, 15, 25, 50],
    [
        [34.0, 383.0, 566.0, 748.0, 980.0, 1264.0, 1527.0, 1700.0],
        [131.0, 450.0, 586.0, 826.0, 995.0, 1280.0, 1537.0, 1700.0],
        [291.0, 517.0, 627.0, 850.0, 1010.0, 1310.0, 1547.0, 1700.0],
        [454.0, 526.0, 696.0, 870.0, 1038.0, 1340.0, 1590.0, 1700.0],
        [491.0, 603.0, 747.0, 890.0, 1050.0, 1390.0, 1635.0, 1700.0],
        [718.0, 841.0, 1039.0, 1076.0, 1332.0, 1523.0, 1700.0, 1700.0],
    ],
]
AI_INFLUENCE_ELO_GRID = [
    [0.0, 0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0],
    [0, 5, 10, 15, 25, 50],
    [
        [217.0, 439.0, 572.0, 768.0, 960.0, 1227.0, 1449.0, 1521.0],
        [302.0, 551.0, 580.0, 800.0, 1028.0, 1257.0, 1470.0, 1529.0],
        [388.0, 572.0, 619.0, 839.0, 1077.0, 1305.0, 1490.0, 1561.0],
        [467.0, 591.0, 764.0, 878.0, 1097.0, 1390.0, 1530.0, 1591.0],
        [539.0, 622.0, 815.0, 953.0, 1120.0, 1420.0, 1560.0, 1601.0],
        [772.0, 912.0, 958.0, 1145.0, 1318.0, 1511.0, 1577.0, 1623.0],
    ],
]
AI_FIGHTING_SCORELOSS_ELO = [
    (0.5, 1300),
    (1.0, 1200),
    (1.5, 1100),
    (2.0, 1050),
    (3.0, 1000),
    (5.0, 800),
    (10.0, 600),
]

AI_PICK_ELO_GRID = [
    [0.0, 0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0],
    [0, 5, 10, 15, 25, 50],
    [
        [-533.0, -515.0, -355.0, 234.0, 650.0, 1147.0, 1546.0, 1700.0],
        [-531.0, -450.0, -69.0, 347.0, 670.0, 1182.0, 1550.0, 1700.0],
        [-450.0, -311.0, 140.0, 459.0, 693.0, 1252.0, 1555.0, 1700.0],
        [-365.0, -82.0, 265.0, 508.0, 864.0, 1301.0, 1619.0, 1700.0],
        [-113.0, 273.0, 363.0, 641.0, 983.0, 1486.0, 1700.0, 1700.0],
        [514.0, 670.0, 870.0, 1128.0, 1305.0, 1550.0, 1700.0, 1700.0],
    ],
]


TOP_MOVE_DELTA_SCORE = "top_move_delta_score"
TOP_MOVE_SCORE = "top_move_score"
TOP_MOVE_DELTA_WINRATE = "top_move_delta_winrate"
TOP_MOVE_WINRATE = "top_move_winrate"
TOP_MOVE_VISITS = "top_move_visits"
# TOP_MOVE_UTILITY = "top_move_utility"
# TOP_MOVE_UTILITYLCB = "top_move_utiltiy_lcb"
# TOP_MOVE_SCORE_STDDEV = "top_move_score_stddev"
TOP_MOVE_NOTHING = "top_move_nothing"


TOP_MOVE_OPTIONS = [
    TOP_MOVE_SCORE,
    TOP_MOVE_DELTA_SCORE,
    TOP_MOVE_WINRATE,
    TOP_MOVE_DELTA_WINRATE,
    TOP_MOVE_VISITS,
    TOP_MOVE_NOTHING,
    # TOP_MOVE_SCORE_STDDEV,
    # TOP_MOVE_UTILITY,
    # TOP_MOVE_UTILITYLCB
]
REPORT_DT = 1
PONDERING_REPORT_DT = 0.25

SGF_INTERNAL_COMMENTS_MARKER = "\u3164\u200b"
SGF_SEPARATOR_MARKER = "\u3164\u3164"
