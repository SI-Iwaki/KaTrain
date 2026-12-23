---
description: 計測・SGF 処理・デバッグ用スクリプトを書く／動かすときの落とし穴
paths:
  - "tools/**"
  - "katrain_debug/**"
  - "docs/superpowers/specs/calibration-data/**"
---

# 計測・SGF 処理のスクリプト

計測の設計と判定の注意は `/enigma-measure`。

## やってはいけないこと（スクリプト）

- **実戦ログから復元した SGF の「最初の着手の色」を AI の手番と読まない** — AI の手番は戦略ログの `depth` の偶奇で決まる（`[Parity9Strategy] Endgame: depth=1,3,5…` の奇数＝1手打たれたあとに着手＝**白番**）。実測 2026-08-08 で2回踏んだ: `--batch --player B` で人間側を評価して「一致率100%・外しゼロ」という無意味な結果を出し、在庫プローブも `range(1,61,2)` で相手側を測って**誤った在庫**（「ヨセ15判断のうち13手に0.5目以内の代替」＝正しくは ≤0.1 で4手）を報告した。ログ→SGF 復元のときは AI の手番を判定して記録すること
- **Kivyモジュールをimportするスクリプトでargparseを使う場合、`os.environ["KIVY_NO_ARGS"] = "1"` を先頭で設定する** — KivyのConfigが`--help`等のCLI引数を横取りする
- **KaTrainのコンソール出力を grep する時は `grep -a` を付ける** — ログ内の `→` 等の非ASCII文字で grep がバイナリ扱いになり `Binary file (standard input) matches` 表示で出力抑制される
- **SGF の構造保存 round-trip で `root.sgf()` / `GameNode.sgf()` を使わない** — `GameNode.sgf_properties` が root の `C/CA/AP/KTV` を自動書換えるため元プロパティが失われる。保存的に出力したいなら `node.properties` を直接シリアライズする（例: `docs/superpowers/specs/calibration-data/clean_sgf_main_line.py`）
- **KaTrain 保存 SGF は variation 多数で `node.children[0]` traversal が main line に届かない** — 短い分岐に落ち込んで数手で打ち切られる。batch_eval 等で実戦全手を評価するには `clean_sgf_main_line.py` で最長パスに前処理する
- **Python スクリプトで `±`・`≈`・日本語等を扱う時は Windows cp932 対応を考慮する** — ファイル書き出し時（`>`）は `PYTHONIOENCODING=utf-8` で壊れバイト化を防ぐ。CLI 出力（print）は cp932 端末で `UnicodeEncodeError` クラッシュするため、ユーザー向け出力は **ASCII のみ推奨**（例: `≈` → `~`）
- **`tasklist` の出力ヘッダーは cp932 環境で文字化けする** — 日本語 Windows では「イメージ名/PID/…」部分が読めないが、データ行の ASCII 値（PID・プロセス名・メモリ）は正常。grep や値抽出は問題なく使える
- **エンジン設定を変えるときに `C:\Users\iwaki\.katrain\analysis_config.cfg` を編集しない** — エンジンが読むのは config.json の engine.config が解決するパッケージ側 `katrain/KataGo/analysis_config.cfg`（実測 2026-08-03: ~/.katrain 側の numAnalysisThreads 4→8 編集は no-op だった）。編集前に実効ファイルを engine.config → find_package_resource の解決で確認する
