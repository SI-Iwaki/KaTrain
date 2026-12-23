---
description: 盤面テーマの仕組みと Kivy / KivyMD の落とし穴（katrain/gui・themes 編集時に参照）
paths:
  - "katrain/gui/**"
  - "katrain/themes/**"
  - "katrain/gui.kv"
  - "katrain/popups.kv"
---

# GUI とテーマ

## 盤面テーマ（盤・碁石のデザイン）

設定 →「盤面テーマ」のドロップダウンで切り替える（`general/board_theme`、既定 `default`）。
テーマ = 1ディレクトリで、中の `theme*.json` が `katrain/gui/theme.py` の `Theme` 属性を
上書きし、同名の画像（`board.png` / `B_stone.png` / `W_stone.png` 等）がそのまま差し替わる。

- 同梱: `katrain/themes/<名前>/`（上流 https://github.com/sanderland/katrain の themes/ 由来。出典は同 README）
- ユーザー追加: `~/.katrain/themes/<名前>/` に同じ構成で置くと一覧に出る
- 適用順は デフォルト → `~/.katrain/theme*.json`（従来からのベタ置き＝常時適用）→ **選択テーマ**。
  画像の探索順も同じ向き（`resource_find` は `reversed(resource_paths)` を走るので後勝ち）

**即時反映されるのは盤の描画だけ**（盤テクスチャ・碁石・線・星・評価ドット・地合い・最善手マーク＝
すべて描画時に `Theme.` を読む）。`.kv` に焼かれる右パネル背景色・フォント・グラフ背景は再起動が要る。

やってはいけないこと:

- **`Theme` への setattr を巻き戻さずにテーマを重ねない** — 起動時1回の一方向適用だったものを
  切り替え可能にしたので、前のテーマが書いたキーを覚えて（`_applied_keys`）デフォルトへ戻してから
  次を適用する。戻さないと「default に戻したのに milos の盤が残る」になる
- **探索パスを触ったあとに `Cache.remove("kv.resourcefind")` を忘れない** — `resource_find` は
  結果を60秒キャッシュするので、パスだけ差し替えても古いファイルが返る
- **`cached_texture` のキャッシュ破棄も要る**（`clear_texture_cache`）— パスが変わっても
  同じ名前で以前のテクスチャを返し続ける

## やってはいけないこと（GUI）

- **Kivy/KivyMD のウィジェットを「状態を合わせるため」に作り直さない** — KivyMD のボタン類は `__init__` でグローバルな `theme_cls` に bound method を bind し、`theme_cls` のプロパティは一度も変わらないので死んだ WeakMethod が掃除されず溜まる。Kivy の `bind()` は重複チェックで既存 observer を**全部デリファレンス**するので 1 回の bind が observer 数に比例して遅くなる（実測 0.012ms@0 → 6.3ms@20k）。`CollapsablePanel` がプレイ／解析のモード切替のたびにタブボタンを作り直していたため、詰碁の自動ループでキャプチャ反映が **+12〜16ms/問 ずつ線形に**伸びた（300 問で 1.7→5.7 秒。オブジェクト数・メモリ・スレッド数は平坦＝普通のリーク指標では見えない。実測 2026-08-23・spec `2026-08-23-tsumego-capture-latency-growth.md`）。GUI スレッドの停止は関数をラップしても見えないので、フレーム間隔＋停止中の `sys._current_frames()` サンプリング＋`gc.get_objects()` の型別センサス差分で探す（プローブ `docs/superpowers/specs/calibration-data/tsumego/capture_loop_latency_probe.py`）
