# CLAUDE.md

KaTrain v1.17.1.1 の個人用改修版（囲碁AI学習ツール）。Python 3.12 / Kivy / KataGo v1.18.2（CUDA）。
今の重点は、AI戦略「難解＋」（`ai:enigma9plus` / `ai:enigma13plus` / `ai:enigma19plus`）の強化。

## 難解＋の目標（2026-12時点）

- 自分の最善手一致率と正確度を下げる。相手が間違えやすい罠の鋭さは保つ。
- 勝率は保つ範囲を決めてある: 13路・19路は6〜7割で、9段相手に全勝させない。9路は囲碁クエスト2500相当の相手に7〜8割。
- 勝率を上げること自体は目標ではない。不自然に大差で負ける碁は減らす。
- 明らかに人間らしくない手で一致率を稼がない。

## 任せる範囲

確認なしで進めてよい: 調査、実装、関連テスト、記録の更新、`master` へのコミット。

次の4つは、内容を示して先に聞く:

- プッシュ
- `C:\Users\iwaki\.katrain\config.json`（ユーザーのKaTrain設定）の変更
- AIの打ち方の既定値の変更。新しい機能を既定OFFで足すのは聞かなくてよい
- ファイルの削除（その作業中に自分で作った一時ファイルは除く）

頼まれたことだけを行う。ほかに直したい点を見つけたら、手を付けずに最後に挙げる。

## 進め方

- 目標と守る条件が分かれば、手順は自分で決める。
- effort は普段 `medium`。難しい設計や原因不明の不具合で `xhigh` が向くと思ったら、作業前に提案し、返事を待ってから変える。終わったら `medium` に戻すよう伝える。
- Geminiなど他のAIの案や指摘は、コードと実測で確かめてから採否を決める。違うと思ったら根拠を添えて言う。
- 普通のコード修正では、変更に関係するテストを1回通す。全体のテストは、広い範囲に影響する変更の最後に1回。通ったテストの再実行や、頼まれていない速度比較はしない。
- 再現しにくい不具合と、KataGoへの問い合わせや着手選択を変える改修は、必要なだけ確かめる。
- 無関係に見える失敗は、メモリにある既知の失敗と照合する。

## 戦略の計測（段階式）

通常の修正と違い、戦略の比較では新旧の比較と繰り返しの計測が必要になる。手順の詳細は `/enigma-measure`。

1. 同じ局面での比較か、少ない対局数で当たりを見る。この段階では「効果あり」と言わない。
2. 見込みのある案だけ、自己対局を20ペア以上で測る。`--batch` の比較は3回の平均を取る。
3. 最後はユーザーの実対局で確かめる。

判断を誤らないための決まり:

- 失敗していた例の回復だけでなく、成功していた例が壊れた割合も測り、差し引きで決める。
- 測る前に、両方の条件が本当に違う設定で走ることを、設定を読む側のコードで確かめる。
- 一致率だけで良し悪しを決めない。実損失、勝率、正確度と並べて読む。
- 1局の結果から「この場面には候補がない」と一般化しない。
- 計測やログを足す前に、既存のデータが答えていないか、答えが出たら何を変えるのかを確かめる。
- 自己対局は、ユーザーがKaTrainで対局している間は走らせない（GPUを取り合う）。

## 報告の仕方

- 日本語で短く書く。結論、数字の意味、次に決めることの順。
- 専門用語や内部の名前は、初めて出すときに一言で説明する。
- 確かめたことと推測を分ける。未計測のものは未計測と書く。
- Gemini向けの文章は、設計の相談が要るときか頼まれたときだけ、コピーできるブロックで付ける。

## 起動とテスト

```bash
python -m katrain                 # 起動（小窓は --compact）
pytest tests/<対象>.py             # humanSLモデルが無い環境では tests/test_ai.py を除く
python tools/compile_mo.py        # .po を変えたら必ず実行する
python tools/build_manual.py      # docs/manual/src を変えたら実行する
# 1局面だけ戦略を動かす（対局は不要）
python -m katrain_debug --sgf FILE --move N --strategy enigma13plus --output json
# 自己対局で2条件を比べる
python -m katrain_debug.selfplay run --arm A=enigma13plus --arm B=enigma13plus:KEY=VAL --size 13 --pairs 20 --label NAME
```

- 起動が WinError 4551 で失敗したら `.claude/rules/environment.md` を読む。
- 詳しいログは、ユーザー設定の `debug_level` を1にすると出る。

## KataGoの値の読み方

- `winrate` は常に黒から見た値。白番なら `1 - winrate`。
- `parent_node.winrate` は打つ前、`cands[0]["winrate"]` は最善手を打った後の値。
- `pointsLost` は負にもなる。表示では0未満を0にし、計算では生の値を使う。
- 候補の損失は通常解析（`cn.candidate_moves`）で測る。`wideRootNoise=0` の結果や、humanSL付きの問い合わせの `scoreLead` は使わない。
- 読む量は `request_analysis(..., visits=N)` で変える。`extra_settings` の `maxVisits` は効かない。
- `next_move` を渡すと ownership は出ない。先読みの問い合わせは、本番と ownership の有無をそろえる。
- 独立した問い合わせは、まとめて発行してから待つ。

## 設定ファイル

- 設定キーを足すときは `katrain/config.json` と `katrain/core/constants.py` に入れ、ユーザー設定に足す内容を示して確認を取る。ユーザー設定に無いキーはGUIに出ない。
- ユーザー設定は、KaTrainが起動していないときに変え、変えた後に読み直す（起動中の変更は終了時に消える）。
- エンジンが読むのは `katrain/KataGo/analysis_config.cfg`。`~/.katrain/analysis_config.cfg` を変えても効かない。エンジン設定と `katago.exe` は、頼まれない限り変えない。
- 値を変えたら、対応する参照資料（下の表）とマニュアル `docs/manual/src/` も直す。

## コードの決まり

- コミットメッセージは日本語のConventional Commits（`feat(enigma): …`）。
- 既存の `.py` には全体整形をかけない。未整形のファイルが多く、無関係な差分が出る。周りの書き方に合わせ、新規ファイルだけ `python -m black --line-length 120` をかける。
- 改行コード（CRLF / LF）はファイルごとに違う。元のまま保つ。
- worktreeで動かすときは `PYTHONPATH=<worktreeのルート>` を付ける。付けないと本体側のコードが読み込まれる。
- 画面に出すスクリプトの出力はASCIIにする（Windowsのcp932で落ちる）。
- 大きいログや一次記録は全部読まず、必要な行や節だけ取り出す。

## 触る前に読む資料

対象を触る前に、まだ読んでいなければ読む。大きい資料は見出しで該当する節だけ読む。

| 対象 | 資料 |
|---|---|
| `katrain/core/ai.py`・`engine.py` | `.claude/rules/ai-core.md`（共通の注意と、戦略別資料の一覧） |
| 難解・難解＋ | `docs/ai-reference/enigma.md`（今の動作と値）、`enigma-history.md`（実測と見送った案） |
| そのほかの戦略 | `docs/ai-reference/` の戦略別ファイル |
| `constants.py`・`config.json`・`base_katrain.py` | `.claude/rules/ai-settings-gui.md`、`base-katrain-config.md` |
| 詰碁 | `.claude/rules/tsumego.md`、`tsumego-parameters.md` |
| 盤面監視・観戦・小窓・重ね描き | `.claude/rules/board-watch.md` |
| 自己対局 | `.claude/rules/selfplay.md` |
| `katrain/gui/`・テーマ | `.claude/rules/gui.md` |
| 計測・SGF処理のスクリプト | `.claude/rules/analysis-scripts.md` |
| 上流の移植・エンジン差し替え・起動の失敗 | `.claude/rules/environment.md` |
| 対局ログ・詰碁ログ | `/log-analysis` |

- ファイル構成の一覧は `docs/repo-map.md`。
- 設計と実測の一次記録は `docs/superpowers/specs/`、索引は同じ場所の `INDEX.md`。過去に見送った案を出し直す前に、索引とメモリを確かめる。
- 計測データは `docs/superpowers/specs/calibration-data/<機能名>/`、自己対局の出力は `experiments/selfplay/`。
- `.claude/rules/` の編集が拒否されたら、別の手段で書き換えず、内容を示して判断を任せる。
