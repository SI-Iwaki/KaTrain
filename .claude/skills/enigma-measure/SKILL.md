---
name: enigma-measure
description: 難解＋などの AI 戦略を比べる・測るときの手順。1局面の再現、バッチ評価（--batch）、自己対局ハーネスの A/B、結果の読み方と判定の落とし穴。戦略の変更の効果を測る、パラメータを比べる、一致率・損失・勝率を集計するときに使う。
---

# 戦略の計測

段階式で進める: 少数で当たりを見る → 見込みのある案だけ自己対局 20 ペア以上 → 最後はユーザーの実対局。少数の結果で「効果あり」と言わない。
自己対局を走らせる前に `.claude/rules/selfplay.md`、スクリプトを書く前に `.claude/rules/analysis-scripts.md` を読む。難解＋の過去の実測は `docs/ai-reference/enigma-history.md`。

## 判断を誤らないための決まり

- **改修の効果を「以前失敗していたケース」だけで測らない** — それは**結果で選別した標本**で、手を入れ替える変更なら何であれ一定割合が「回復」する。必ず**以前成功していた側の破損率**も測り、差引で判断すること（実測 2026-08-10: 詰碁で「拮抗手番の読みを 1800→5000visits に深くする」案は、誤答手順145本のうち**22本＝15.2%が回復**したので採用しかけたが、**正解手順60本に同じ設定を掛けると9本＝15.0%が壊れた**＝ただのシャッフル。420手順に外挿して 回復+27.5 / 破損−35.9 ＝ **差引 −8.3手順**、しかも所要時間は倍。run 間ノイズ 3.3% と比べて「4倍だから本物」という推論は**回復側にしか適用していなかった**のが誤り）。**解析条件を変える改修は特にこれを踏みやすい**（手の入れ替えが盤面全体に及ぶ）。逆に、解析を一切変えず採用判断だけを狭める改修（例 `promotion_dominant_requires_success`）は、発火しない手番がビット単位で同一なのでこのシャッフルが構造的に起きない
- **A/B を設計したら、着手する前に「両アームが本当に違う設定で走るか」を確かめる** — 計測ハーネスが既に片方の設定で走っていると、A/B は**両アーム同一の null 実験**になり、出た答えが「差分なし」でも「効果あり」でもどちらも情報量ゼロになる。**フラグが効いていることを、フラグを読む側のコードで確認してから測ること**: ハーネスがローカルの settings dict だけを書き換えても、`_solver_settings`（`ai.py`）は `katrain.config("tsumego_capture")` を引き直すので戦略には届かない（この取りこぼしは `--capture-settings` と `--no-solver-cache` で1回ずつ起きた。`answer_book_replay.py` は両方とも戦略側へ伝播させる。`--no-solver-cache` の修正前に「cold で測った」と記録した実験は、手番側が warm）。本番と計測の差も見る: 本番の presolve スレッド（`__main__.py` の `_solver_presolve`）は `_apply_tsumego_region` より前に起動するので hint=閉包 bbox になりうるが、`answer_book_replay.py` と `generate_move_e2e.py` は hint=ROI で走る。経緯は spec `2026-08-15-tsumego-extraction-expansion-design.md` §0.8
- **診断（ログ・計装）を足す前に、(a) 既存データが同じ問いに答えていないか (b) 答えが分かって初めて取れる行動があるか、を見る** — 両方 No なら実装しない。実測 2026-08-16: 「Rust カーネルの Err 種別（deadline/node/ply）を Python 側ログへ」（spec §0.6-2）は、**`opt-budget.jsonl`〈938行・コミット済み〉が既に答えていた** — cap を 500/1000/1500/3000ms と**6倍振った因果操作**で optimize の中央値経過が 507/1008/1506/3003ms と cap を 1:1 で追い、**Err は deadline** で確定（問題レベル status は7 arm すべて不変＝変化 0/134）。しかも種別が判った後に取れる唯一の行動（`OPT_TIME_MIN_MS` / `solver_time_limit_ms` を緩める）は `fac1edb` が**逆方向に締めて −26%** を取ったばかりで衝突する。**「未追跡だから調べる」は理由にならない**（spec に「未追跡」と書いてあっても、翌日のコミットが決着させていることがある＝起票前に直後のコミットを見る）。なお本環境は 2026-11-13 まで `cargo` が SAC でブロック（`os error 4551`）されていて **DLL を再ビルドできなかった**（SAC をオフにしたので今は再ビルドできるはず＝未確認）。DLL を再ビルドしないまま`native/tsumego/src/` だけ変更すると git 追跡済み DLL と乖離したままコミットされる
- **「その局面クラスに在庫が無い」を n=1 の対局から一般化しない** — 実測 2026-08-08: 校正局（38手で終局）のヨセ4手に安い代替手が無かったことから「9路のヨセに無料の在庫は存在しない」と結論したが、**その碁は本当のヨセに入る前に終わっていた**。60手の実戦で測り直すとヨセ帯に同値手が実在し、ヨセを丸ごとロックしていた設計が一致率の最大のボトルネックだった（31判断中16手＝52%を最善手に固定）。局面クラスの在庫を否定するなら、**そのクラスが十分な手数ある対局**で測る
- **「一致率を下げる」施策の良し悪しを一致率だけで判定しない** — 一致率は**損失を過小評価するほど下がる**ので、壊れた測り方は良いスコアに見える（実測 2026-08-08: 候補プールを通常解析に直したら `ai_top_move` は 52.6%→57.9% と**悪化**したが、実損失は 11.04→5.82目と半減した＝消えた外し1手は「2.54目のつもりで 4.03目払っていた」偽の外しだった）。必ず **実損失合計 / `mean_ptloss` / Top5 一致率**と並べて読む

## 道具とコマンド

**戦略デバッグCLI**: 対局不要で任意の局面の戦略意思決定を再現・確認（KataGo起動あり、約30秒）:
```bash
python -m katrain_debug --sgf FILE --move N --strategy hunt [--settings key=val ...] [--output text|json]
```
対応戦略: `human`, `pro`, `fighting`, `siege`, `hunt`, `hunt_diverge`, `diverge` 等（一覧は `katrain_debug/runner.py` の `STRATEGY_NAME_MAP`）。`--output json` でパース可能な構造化出力。

**バッチ評価モード（`--batch`）**: 1局通しでAI最善手一致率・平均損失・正確度を算出。パラメータ調整に使用:
```bash
# 全手・両色で評価
python -m katrain_debug --sgf FILE --strategy hunt --batch
# 白番のみ評価
python -m katrain_debug --sgf FILE --strategy hunt --batch --player W
# 手数範囲を指定（中盤のみ）
python -m katrain_debug --sgf FILE --strategy hunt --batch --move-range 51-180
# パラメータを変えて比較
python -m katrain_debug --sgf FILE --strategy hunt --batch --settings hunt_max_loss=4.0 hunt_focus_stddev=5.0
```
出力: Settings（パラメータ値）、Aggregate Stats（Overall/B/W/Opening/Middle/Endgame別の Top1一致率・Top5一致率・平均損失・正確度）、Notable Divergences（損失2.0超の手一覧）。`--output json` で全手の詳細をJSON出力（batch は top-level `stats.overall.ai_top_move` 等、単一局面 `--move N` は `result.explanation` / `result.move` にネスト）。KataGoは1回だけ起動し、205手の局で約10分。
追加メトリック（全戦略）: Lambdago Metrics ブロックに **Choice-vs-Median Gap**（選択手 vs 候補手中央値の損失差、負ほど AI 寄り、勝率 95% 超の手は除外）と **Post-98% Slack**（勝率 98% 到達後の平均損失変化、正なら勝勢で手が緩むサイン）を表示。lambdago 論文 (arXiv:2009.01606) 由来の診断指標で、jigo モードの人間らしさ評価に使用。詳細は `docs/superpowers/specs/2026-04-14-lambdago-cheat-metrics-design.md`。

**`--batch` はログ要約モード**: per-move `[StrategyName]` debug ログ（`Fallback triggered` / `Safety valve` / `Filter: N → M passed` 等）は抑制される。フィルタ動作やフォールバック発動率を確認したい場合は `--move N` で個別実行すること。

**戦略別 runtime の差**: `jigo` は温度サンプリングを使わず argmax 選択のみのため戦略側は決定的。120-220 手の SGF で **約 2-3 分/run**。ただし **KataGo 事後解析の並列探索非決定性により実測 3-run stdev は ai_top_move で ~0.03、mean_ptloss で ~0.05 程度**発生し、同一コードでも手選択が 10-30% run 間で変動する。パラメータ比較時は必ず 3-run 平均を取ること（hunt/fighting 等は温度サンプリング込みで ~10 分/run）。

**自己対局ハーネス**（`python -m katrain_debug.selfplay`・spec `2026-09-23-selfplay-harness-design.md`）: 戦略 vs humanSL ボット（実戦の相手に校正）を無人で N 局打たせ、本物の `game_report` で両者の一致率・勝敗・目差を集計する。**実戦中の KaTrain と同時に走らせない**（起動中の katago.exe があれば止まる。GPU を取り合うと実戦の AI が maxTime に当たる）。
```bash
# A/B（全アームが同じ seed。アームの書式は <名前>=<runner の戦略名>[:key=val,...]）
python -m katrain_debug.selfplay run --arm A=enigma13plus --arm B=enigma13plus:enigma13plus_max_loss=2.0 --size 13 --pairs 20 --label maxloss-ab
# 集計し直し・対の差／落ちた実行の再開／実戦の保存 SGF の両者のレポート
python -m katrain_debug.selfplay summarize experiments/selfplay/<dir> --compare A B
python -m katrain_debug.selfplay run --resume experiments/selfplay/<dir>
python -m katrain_debug.selfplay report-sgf FILE.sgf
```
出力は `experiments/selfplay/<YYYYMMDD_HHMM>_<label>/`（`summary.txt` / `games.jsonl` / `moves.jsonl` / `sgf/` / `logs/`）。主指標は WATCH 木の局ごとの一致率。KataGo の探索は非決定的なので**最低 20 ペアで比べる**。**走らせる前に `.claude/rules/selfplay.md` を Read すること**（投了モデル・投了なし／接戦ストレス層・停止規則の延長・相手ボットの校正・9路・定跡を知る相手・再開と合算の検査・`WARN integrity` の読み方・全コマンド例）。

**CLI検証（対局不要）**: 特定局面でのAI戦略の挙動を即座に確認:
```bash
python -m katrain_debug --sgf tests/data/ogs.sgf --move 30 --strategy hunt --output text
python -m katrain_debug --sgf tests/data/ogs.sgf --move 30 --strategy hunt --output json 2>/dev/null | python -c "import sys,json; print(json.dumps(json.loads(sys.stdin.read()), indent=2))"
```

**バッチ評価（1局通し）**: 戦略のAI一致率・損失を一括計測してパラメータ調整:
```bash
python -m katrain_debug --sgf tests/data/panda1.sgf --strategy hunt --batch --player W
```

**詰碁の回帰（ソルバ単体・E2E）**: 手順・ケース表・注意点は `.claude/rules/tsumego.md` の「回帰テスト」節を参照。
