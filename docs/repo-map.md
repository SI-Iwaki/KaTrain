# リポジトリの地図

## 資料の置き場所（2026-12-23 に分け直した）

過去の記録（`docs/superpowers/`）に出てくる旧名は、次のように読み替える。

| 旧 | 今 |
|---|---|
| `.claude/rules/ai-parameters.md`・`ai-strategies.md` の難解・難解＋の節 | `docs/ai-reference/enigma.md`（今の動作と値）・`enigma-history.md`（実測と見送った案） |
| 同じ2本のほかの戦略の節 | `docs/ai-reference/` の戦略別ファイル（一覧は `.claude/rules/ai-core.md`） |
| `.claude/rules/ai-parameters.md` の「エンジン設定」・`ai-humanstyle.md` | `.claude/rules/ai-core.md` |
| `.claude/rules/log-analysis.md` | `.claude/skills/log-analysis/`（`/log-analysis`） |
| CLAUDE.md の「KataGo 解析結果の扱い」「やってはいけないこと」 | `.claude/rules/ai-core.md`・`analysis-scripts.md`・`gui.md`・`environment.md`・`ai-settings-gui.md`、`/enigma-measure`、`/log-analysis` |
| CLAUDE.md の戦略デバッグ CLI・バッチ評価・自己対局 | `.claude/skills/enigma-measure/`（`/enigma-measure`） |
| CLAUDE.md の「ランタイム設定ファイル」「技術スタック」 | `.claude/rules/environment.md` |

KaTrain v1.17.1.1 修正版。囲碁AI学習ツール。

- 上流リポジトリ: https://github.com/sanderland/katrain
- 上流との同期: git remote `upstream`（`git fetch upstream --tags`。fork は git 履歴を共有しないので merge も cherry-pick もできない＝差分を読んで手で移植する）。2026-09-04 に v1.20.0 までの修正を移植済み。移植した／しなかったものの一覧と、同日のエンジン切替（v1.18.2 CUDA＋transformer b10c384）・詰碁再校正の経緯は `.claude/rules/environment.md`
- ランタイム設定: `C:\Users\iwaki\.katrain\`

主な改修は3系統。該当 rules は `paths:` frontmatter で対象ファイルに触れた時点でロードされる（**コンテキストに無ければ着手前に Read**＝CLAUDE.md「触る前に読む資料」参照）:

| 系統 | 内容 | 触る前に読む |
|---|---|---|
| Human-like AI 戦略 | 悪手フィルタに加え、力戦派 / 攻城 / 狩猟 / 一致率低減 / 持碁 / 一致率追随（9路）/ 難解（9・13・19路）/ 難解＋（9・13・19路＝罠探索の拡張＋ΔE 床の改良版・`EnigmaPlusMixin`）/ 擬態（13路＝相手より低い一致率で勝つ・`Mimic13Strategy`）/ 一致率ひかえめ（旧名 韜晦・9・13・19路＝勝ち優先で自分の一致率を絶対目標まで下げる・序盤の窓を難解＋に任せる研究外しの層〈既定 OFF〉つき・`Veil9Strategy`） | `.claude/rules/ai-core.md`（共通の注意・フィルタ実装・資料の一覧）<br>`docs/ai-reference/`（戦略別の設計と値） |
| 詰碁 | 画面キャプチャ→盤面認識→枠→着手選択 `ai:tsumego`→死活ソルバ（Rust df-pn）→回答帳 | `.claude/rules/tsumego.md`（設計と落とし穴）<br>`.claude/rules/tsumego-parameters.md`（パラメータ値） |
| 盤面監視 | `board_watch.py`: BlueStacks 上の対局アプリ（黄盤＝囲碁クエスト系／明るい木目盤／野狐囲碁の PC 版・スマホ版）の着手を検出して人間側の手として片方向注入（トグル `ctrl+alt+d`）。AI の色の自動判定と連続対局、AI の着手をアプリ盤の真上に示す輪（`screen_marker.py`・難易度の色分けは `move_difficulty.py`・最善手／第一感／人間らしい手／罠かどうかを輪の中の字で並べる複数候補の表示と、表示した候補をアプリで打ったときの決定手の差し替えは `move_candidates.py`）、交点へのカーソル移動（`screen_cursor.py`・クリックはしない）、5分進まなければ自動停止 ／ `tsumego_autoloop.py`: 詰碁の自動ループ（ADB でアプリを操作。トグルは `ctrl+alt+a`。spec `2026-08-23-tsumego-autoloop-design.md`） ／ 観戦モード: 黒白とも画面から来る対局（プロの対局など）を取り込んで分析するだけ（`board_spectate.py`・トグル `ctrl+alt+w`・spec `2026-11-15-spectate-watch-design.md`） ／ 小窓: 対局アプリと並べるための小さい表示（グラフ＋レポート ⇔ 盤・`ctrl+alt+s`・`--compact` 起動・spec `2026-12-22-compact-window-design.md`） ／ 重ね描き: アプリの盤の真上に地の見込み・死に石・候補手の損失を描く（`board_overlay.py`・`ctrl+alt+e`・既定 OFF・spec `2026-12-22-board-overlay-design.md`） | `.claude/rules/board-watch.md`（機能の全体像と設定キー）<br>`docs/superpowers/specs/2026-08-18-board-watch-design.md` |

## ディレクトリ構造

```
katrain/
  core/               -- コアロジック（主要ファイルのみ記載）
    ai.py             -- AI着手生成（改修クラス: HumanStyle / Fighting / Siege / Hunt / HuntDivergence / Divergence /
                         Jigo / Jigo9 / Parity9 / Enigma9 / Enigma13 / Enigma19 / EnigmaPlusMixin（Enigma9Plus / Enigma13Plus / Enigma19Plus） / Mimic13 / Veil9（Veil13 / Veil19） / TsumegoOwnership / TsumegoSolver）
    constants.py      -- 定数、AI設定ウィジェット定義（AI_OPTION_VALUES）
    engine.py         -- KataGoエンジン管理
    game.py           -- ゲーム状態管理
    game_node.py      -- 棋譜ノード
    sgf_parser.py     -- SGFパーサ
    base_katrain.py   -- 設定管理・アプリベース
    board_watch.py    -- 対局盤面の監視モード（アプリ側の着手を検出し人間側の手として注入。トグル ctrl+alt+d）
    first_move_warmup.py -- 難解＋の黒番の初手の準備（対局を待つ間に空の盤を読み、KataGo のキャッシュだけ温める）
    compact_window.py -- 小窓の配置計算と Win32（spec 2026-12-22-compact-window-design.md。Kivy 非依存）
    board_overlay.py  -- アプリの盤への重ね描き（地の見込み・死に石・候補手の損失。印の決定・描画・窓。Kivy 非依存）
    board_spectate.py -- 観戦モード（黒白とも画面から来る対局を取り込んで分析。同期判定・取り込み・対局情報。トグル ctrl+alt+w）
    screen_ocr.py     -- Windows 標準 OCR（screen_ocr.ps1）で野狐のパネルからコミ・アゲハマを読む（観戦の開始時と再取り込み時のみ）
    screen_marker.py  -- 対局監視で AI の着手をアプリ盤の真上に輪で示す（Win32 の最前面・クリック透過窓。Kivy 非依存）
    screen_cursor.py  -- 対局監視で AI の着手の交点へマウスカーソルを運ぶ（SetCursorPos のみ・クリックしない。Kivy 非依存）
    tsumego_autoloop.py  -- 詰碁の自動ループ（ADB 操作・正誤検知・ヒント歩きで回答帳へ自動収穫・台帳 ~/.katrain/tsumego_ledger.jsonl。トグル ctrl+alt+a）
    tsumego_capture.py   -- 詰碁アプリ画面キャプチャ→盤面認識→SGF化（Kivy非依存、CLI: python -m katrain.core.tsumego_capture）
    tsumego_problem.py   -- 死活ソルバの問題抽出（region閉包・型判定。KataGo/Kivy非依存）
    tsumego_solver/      -- 死活ソルバ本体（model/board/reference=Python参照実装、native=Rustカーネルctypesラッパ+DLL）
    tsumego_solver_api.py -- ソルバセッション（§9.1照会プロトコル・コウ禁回避・再抽出・投機・永続キャッシュ）
    tsumego_answer_book.py -- 回答帳（正解手順の記録と、盤の8対称キーで一致する再出題の0秒再生）
    log_archive.py    -- 30日より古い詰碁ログを logs/archive/tsumego_YYYYMM.zip へ畳む
    opening_fast.py   -- 難解＋19路の「序盤を速く打つ」の窓の判定と探索数（ai.py と game.py が共有）
    move_difficulty.py -- 盤面監視の輪の難易度判定（13・19路は 速着手／普通／長考手、ほかは 明らか／普通／難解）
    move_candidates.py -- 盤面監視の複数候補の表示（最＝最善手／感＝第一感／人＝人間らしい手／全／罠）と差し替え対象の判定
    ...               -- utils.py, lang.py, contribute_engine.py, tsumego_frame.py 等
  gui/                -- Kivy GUIウィジェット
    compact_view.py   -- 小窓の切り替え（ctrl+alt+s・`python -m katrain --compact`）。中身は widgets/compact_panel.py
    widgets/shortcut_hints.py -- 画面に常に出すショートカットの一覧（全体表示の最下段と小窓）。ホットキーを足したら GLOBAL_HINTS にも足す
    overlay_view.py   -- 重ね描きと KaTrain のつなぎ（ctrl+alt+e・設定 board_watch/overlay・overlay_layers）
    theme_manager.py  -- 盤面テーマ（盤・碁石）の一覧と切り替え（設定 general/board_theme）
    ai_help.py        -- AI設定画面の説明欄（概要＋「■ 英語キー（日本語名）［既定］: 解説」の一覧。訳文は .po の aiopt:<key>）
  themes/             -- 同梱の盤面テーマ（koast / lizzie / milos。1テーマ=1ディレクトリ）
  config.json         -- パッケージ同梱のデフォルト設定
  i18n/               -- 多言語リソース
native/tsumego/       -- 死活ソルバの Rust カーネル（DFS+df-pn。ビルド: cargo build --release --target x86_64-pc-windows-gnu → katrain/core/tsumego_solver/katrain_tsumego.dll へコピー）
tests/                -- テスト
tools/                -- compile_mo.py（.po→.mo）/ build_manual.py / manual_screenshots.py / grep_tsumego_logs.py / warm_katago_sac.ps1
katrain_debug/        -- 戦略デバッグCLIツール（KaTrain本体と独立）
  cli.py              -- argparseエントリポイント
  runner.py           -- SGF→局面構築→戦略実行パイプライン（単一局面）
  batch_eval.py       -- 1局通しバッチ評価（AI一致率・損失算出）
  katrain_stub.py     -- Kivy依存なしのKaTrainスタブ
  selfplay.py         -- 自己対局ハーネスの CLI（run / calibrate / summarize / report-sgf）
  selfplay_game.py    -- 1局（本物の Game・generate_ai_move の写し・本物の game_report・WATCH/STRICT）
  selfplay_opponent.py -- 相手ボット（humanSL 1visit のサンプラー）と待ちループ
  selfplay_hooks.py   -- hp 監査（--hp-audit）と影判定（--shadow）
  selfplay_run.py     -- 実行計画・出力ディレクトリ・再開・要約・校正の集計
  selfplay_stats.py   -- 純関数（日程・投了・WATCH 木・1局/アームの要約・統計）
```

**利用者向けマニュアル**: `docs/manual/index.html`（ブラウザで開く。本文は `docs/manual/src/*.html`、`python tools/build_manual.py` で連結、スクショは `python tools/manual_screenshots.py` で KaTrain を起動して自動撮影＝spec `2026-08-29-user-manual-design.md`）。戦略・設定を変えたらここも更新する

**設計・実測の一次記録**: `docs/superpowers/specs/`。索引は `docs/superpowers/specs/INDEX.md`（実装済み／REJECT／未実装の別つき）。**大きい spec は全読みせず Grep で該当節だけ引く**（最大は詰碁の ownership 199KB / solver 150KB）

**校正・ベースラインデータ**: `docs/superpowers/specs/calibration-data/<機能名>/` のサブディレクトリに機能別で格納。命名規則: `<モード>-vs-<相手>-<YYYYMMDD>[-<色>].sgf`、結果は `<機能>-results-<YYYYMMDD>.md`。既存 SGF は `clean_sgf_main_line.py` で main-line 化してから使う

## rules の足し方

- 詳細な実装ガイド・チェックリストは `.claude/rules/` に格納。`.claude/rules/` は Claude Code の組み込み機能で、**`paths:` frontmatter の無い rules は毎セッション全文がロードされる**（2026-11-15 の実測: frontmatter の無かった3本＝187KB が常時ロードされていた）ので、全 rules に `paths:` を付けてある＝対象ファイルに触れた時点でロードされる。ただし 2026-08-21 に「`paths:` つきの rules が一度もロードされていなかった」実測があるため、保険として `.claude/settings.json` の PostToolUse フック `.claude/hooks/rules_reminder.py` が触った時点で読めと促す。**rules を足すときは必ず `paths:` を付ける**。**該当 rules がコンテキストに無ければ、対象を触る前に自分で Read すること**:
