---
description: AI戦略とエンジンに共通の注意・解析結果の読み方・悪手フィルタの実装・戦略別資料の一覧（ai.py / engine.py 編集時に参照）
paths:
  - "katrain/core/ai.py"
  - "katrain/core/engine.py"
---

# AI 戦略の共通事項

`ai.py` / `engine.py` を触る前に読む。戦略ごとの動作と値は下の一覧の資料にある。大きい資料は見出しで該当する節だけ読む。

## 戦略別資料の一覧

| 戦略（`ai:` の ID） | クラス | 設定キーの接頭辞 | 資料（`docs/ai-reference/`） |
|---|---|---|---|
| HumanStyle（`human` / `pro`） | `HumanStyleStrategy` | `first_impression_*` / `force_star_opening` など | `human.md` |
| 力戦派（`fighting`） | `FightingStrategy` | `fighting_*` / `complexity_*` | `fighting.md` |
| 狩猟・狩猟一致率低減（`hunt` / `hunt_diverge`） | `HuntStrategy` / `HuntDivergenceStrategy` | `hunt_*` | `hunt.md` |
| AI一致率低減（`diverge`） | `DivergenceStrategy` | `diverge*` | `divergence.md` |
| 攻城（`siege`） | `SiegeStrategy` | `siege_*` / `concede_*` | `siege.md` |
| 持碁（`jigo` / `jigo9`） | `JigoStrategy` / `Jigo9Strategy` | `jigo_*` / `jigo9_*` | `jigo.md` |
| 一致率追随・9路（`parity9`） | `Parity9Strategy` | `parity9_*` | `parity9.md` |
| 難解（`enigma9` / `enigma13` / `enigma19`） | `Enigma9Strategy` ほか | `enigma{9,13,19}_*` | `enigma.md`（今の動作と値）・`enigma-history.md`（実測と見送った案） |
| 難解＋（`enigma9plus` / `enigma13plus` / `enigma19plus`） | `EnigmaPlusMixin` / `EnigmaDeficitMixin` | `enigma{9,13,19}plus_*` | 同上 |
| 擬態・13路（`mimic13`） | `Mimic13Strategy` | `mimic13_*` | `mimic13.md` |
| 一致率ひかえめ（`veil9` / `veil13` / `veil19`） | `Veil9Strategy` ほか | `veil{9,13,19}_*` | `veil.md` |
| 詰碁（`tsumego` / `tsumego_solver`） | `Tsumego*Strategy` | — | `.claude/rules/tsumego.md`・`tsumego-parameters.md` |

戦略系 spec の一覧（実装済み／REJECT／未実装の別つき）は `docs/superpowers/specs/INDEX.md` の「AI 戦略」節にある。

**注意**: `2026-05-23-maze-strategy-9x9-design.md`（迷路）と `2026-05-24-ko-strategy-design.md`（コウ）は**未実装**で、`MazeStrategy` / `KoStrategy` はコードに存在しない。Jigo Stage2 の既定解析置換（`2026-04-14-...` / `2026-04-15-...`）は2度とも **REJECT**。

Human-like AI（9段）モードの拡張。悪手フィルタ（スコアベースのフィルタリング）に加え、力戦派（Fighting）・攻城（Siege）・狩猟（Hunt）・狩猟一致率低減（HuntDivergence）・AI一致率低減（Divergence）・地合い勝ち（Jigo）等の戦略モードを追加・改修。

## KataGo 解析結果の扱い（必読）

- **winrate は常に黒視点**: `engine.py` の `override_settings` で `reportAnalysisWinratesAs = "BLACK"` ハードコード。打つ側視点にするには `wr if player=="B" else (1-wr)` で変換
- **`parent_node.winrate` と `cands[0]["winrate"]` は別物**: 前者は `analysis["root"]["winrate"]`（手を打つ前の勝率）、後者は最善手を打った後の勝率。「現在の局面の勝率」を取るなら前者
- **`pointsLost` は符号あり**: 負値 = KataGo 予想より良い手。ユーザー向けには `max(0, pointsLost)` でクランプ、メトリック計算には生の値を使う
- **`request_analysis` に `next_move` を渡すと ownership が強制 OFF になる**: `engine.py` の `ownership = ... and not next_move` / `"includeOwnership": ownership and not next_move` で、呼び出し側が明示的に `ownership=True` を渡しても無効化される。ownership が要る子局面は、使い捨ての複製ゲームで実ノードを作って撃つ（`ai.tsumego_simulation_game` / `Game._region_prefetch_sim`）
- **KataGo の NN キャッシュは ownerMap の有無を区別する**: ownership なしで温めたエントリは ownership 付きクエリで全ミスになる（実測 2026-08-01: ownership なしで先読みした直後の実クエリ 2.70秒＝コールド 2.69秒と同一、ownership を揃えると 0.10秒）。キャッシュ温め目的のクエリは実クエリと ownership を必ず揃えること

## やってはいけないこと（AI戦略・エンジン）

- **中国ルール（area scoring）のパス判定を目数だけで決めない** — area scoring では**ダメを詰めても点数が動かない**（交互に詰める限り差し引きゼロ）ので、「ダメが残っている局面」と「本当の終局」が**どちらも0目差に見える**。実測 2026-08-06（13路・実戦ログ `game_20260806_011214`・手数119）: ダメが13個残り打てる手が41手あるのに `pass_loss=0.10` 目だったため `_AREA_PASS_MARGIN`(0.5) の目数ゲートが強制パスし、`# 終局時はhumanPolicy最上位手を選択（9段はヨセを間違えない）` の分岐へ到達する前に `return` していた。**区別できるのは humanPolicy だけ**（同局面で `humanPolicy(pass)=0.0000`、ダメを詰め切った後は 0.37〜0.75）。目数条件に **humanPolicy がパスを最上位に置いているか**を AND する（`_area_scoring_should_pass`）。自己対局の実測で ply0〜12 にダメを13個すべて詰めてから ply28 で両者パス＝**正常終局する**（humanPolicy に委ねても無限対局にならない）。同じ目数ゲートが HumanStyle / Fighting:human / Siege×2 / Hunt の**5箇所にコピー**されていたので共通純関数に集約済み。**「スコアが動かない＝打つ価値がない」は area scoring では成り立たない**
- **Stage 1（humanSLProfile付き）の`scoreLead`をフィルタ判定に使わない** — バイアスされているため、必ずStage 2のクリーンクエリの値を使う
- **`wideRootNoise=0` で撃ったクエリの moveInfos を「候補の損失」の判定に使わない** — wRN=0 は root の探索を1点に集中させるので、非最善手が浅い visits でしか読まれず**相手の最善応手が見つかっていないぶん打つ側に楽観的**な `scoreLead` を返す（実測 2026-08-08・9路 1000visits: Stage2 は非最善手を 69〜86visits でしか読まず、通常解析〈wRN=0.04・同 visits で 130〜163visits〉と比べて損失が一貫して **1.3〜1.8目小さく**出た。move 14 の F3 は Stage2 で +2.54目→実際は +4.03目）。`PARITY9_MIN_VISITS`(10) のような visit floor は 1visit の蜃気楼しか止められず、**同じ現象が10〜90visits の帯でも起きる**。損失を測るなら候補が広く探索されているクエリ（通常解析 = `cn.candidate_moves`）を使う。そこには `relativePointsLost`（最善手基準・**打つ側視点に符号済み**＝`sign` を掛けてはいけない）・`winrate`・`visits` が揃っており、追加クエリも不要。**root の `scoreLead` の精度が要るクエリと、候補の序列が要るクエリは別物**なので、同じ1本で兼ねようとしない
- **偏差/dodgeメカニズムで生humanPolicyを順位判定に使わない** — proximity/intensity込みのcombined weightを使わないと、攻撃対象から遠い手に差し替わり棋風が崩壊する
- **空間的に離れた2点の座標平均をフォーカス/ターゲット中心に使わない** — 盤の反対側にある2点の平均は「どちらにも近くない幻影中心」になり、実際の戦闘エリアの手がペナルティを受ける。代わりに独立したGaussianのmaxを取る（2アンカーmax方式）
- **`extra_settings={"maxVisits": N}` で解析の visits を変えられると思わない** — `engine.request_analysis` は `maxVisits` を**クエリのトップレベル**に `visits` 引数（既定 `config["max_visits"]`）から入れ、`extra_settings` は `overrideSettings` にしか入らない。KataGo はトップレベルを優先するので override 側は無視される（実測 2026-08-06: top-level 1000 / override 600 のクエリが 1006 visits を返した）。visits を変えたいなら `request_analysis(..., visits=N)` を渡す
- **独立した追加解析クエリは1本ずつ待たない**: KataGo はパッケージ同梱 `katrain/KataGo/analysis_config.cfg`（実効値。`~/.katrain/analysis_config.cfg` はエンジンに参照されない＝`environment.md`「ランタイム設定ファイル」参照）の `numAnalysisThreads=12` で複数クエリを並列処理できる。詰碁の子局面解析は `_start_region_root` / `_wait_region_roots`（`ai.py`）で全部発行してからまとめて待つ形になっているので、解析を追加するときもこの形に合わせる（1本ずつ `_analyze_region_root` を呼ぶループに戻さない）

## エンジン設定（maxVisits）

**`extra_settings`（overrideSettings）に置いた `maxVisits` は効かない**。`request_analysis` は
top-level の `maxVisits` を `visits` 引数（既定 `config["max_visits"]`）から必ず入れ、KataGo は
top-level を優先する（実測 2026-08-06）。歴史的に各戦略の Stage1/Stage2 は dict に 800/600 を
書いていたが**すべて dead キーで、実効は常に GUI の `max_visits`（現在 1000）**だった。
2026-08-11 に dead キーを全戦略から除去（挙動不変・parity9 の 0ef0f32 と同じ扱い）。
悪手フィルタ等の閾値校正はこの実態（config visits）に対して行われてきたので、
**「文書上の 800/600 を効かせる」方向の修正は挙動変更＝再校正が要る。やらないこと**。

| 場所 | 実効値 | 役割 |
|---|---|---|
| Stage1（HumanStyle/Fighting/Siege/Hunt/Divergence・humanSL 着手選択） | config `max_visits`（1000） | humanPolicy + moveInfos。**事後分析と自動で同値**（同じ config キーを共有）＝「Stage1 と GUI を揃える」は構造的に常時成立 |
| Stage1（Jigo/Jigo9・humanPolicy 取得のみ） | **1**（`visits=1` を引数で明示・2026-08-11 修正） | humanPolicy のみ（root NN 出力＝visits 非依存）。旧実装は dead キーのため実際は 1000visits の humanSL 探索を毎手待っていた（実測 0.14〜0.27 秒/手）。**Stage2 失敗時のフォールバックは biased な Stage1 moveInfos → KataGo 最善手に変更**（1visit の moveInfos では代替不能。稀なエンジンエラー経路の failsafe 統一） |
| Stage2（クリーンスコア検証・wRN=0・全戦略） | config `max_visits`（1000） | scoreLead（「独立値 600」は dead キーの想定値で、実際に 600 で走ったことはない） |
| GUI `max_visits`（`~/.katrain/config.json`） | 1000 | 事後分析クエリ。Stage1/Stage2 も同じ値で走る |
| `katrain/KataGo/analysis_config.cfg`（**パッケージ側**。エンジンが実際に読むのはこちら。`~/.katrain/analysis_config.cfg` は参照されない） | 500 | `maxVisits` デフォルト値。個々のクエリは毎回 maxVisits を明示送信するため、cfg 側のデフォルトが効く場面は限定的 |

# HumanStyleStrategy 悪手フィルタ実装ガイド

## 悪手フィルタの仕組み

`HumanStyleStrategy.generate_move()` でKataGoの`moveInfos`を使い、大悪手を除外してからhumanPolicy重みで選択する。

### 二段階クエリ

`humanSLProfile`付きクエリの`scoreLead`はバイアスされ、人間モデルが高確率を与える手のスコアが楽観的に歪められる。そのため二段階でクエリを送信する:

1. **Stage 1（humanSLProfile付き）**: `humanPolicy`を取得するためのクエリ
2. **Stage 2（humanSLProfileなし・wideRootNoise=0）**: 正確な`scoreLead`を取得するためのクリーンクエリ

**両ステージの実効 visits は config `max_visits`（現在 1000）**。旧コードは dict に
800/600 を書いていたが extra_settings の maxVisits は top-level に負けて効かない
dead キーだった（2026-08-11 に除去・挙動不変。詳細は上の「エンジン設定」）。
悪手フィルタ・first_impression_deviation・green_blendのスコア判定はすべてStage 2のクリーンな`moveInfos`を使用する。Stage 2が失敗した場合はStage 1の`moveInfos`にフォールバック（HumanStyle系。**Jigo は 2026-08-11 から Stage1 が 1visit の humanPolicy 取得専用になったため、Stage2 失敗は KataGo 最善手へフォールバック**）。

### スコア計算の注意点

- KataGoの`scoreLead`は**常にBlackの視点**（正 = Black有利）。Whiteの場合は符号反転が必要
- `player_sign = 1 if Black else -1` を使い `loss = player_sign * (best_score - score)` で計算
- 参照点は`move_infos[0]`（最多探索手）ではなく、現在プレイヤーにとっての**真の最善スコア**を使う
- `moveInfos`に含まれない手（探索されなかった手）も除外する

## フェーズ別閾値の詳細

- 序盤境界: `math.ceil(0.14 × 盤面マス数)` — 19路: 1〜50手目、9路: 1〜11手目
- 小さいほど強い（悪手が減る）が、人間らしさも減る
- 現在値: 19路 OPENING=2.8 / NORMAL=5.6、9路 OPENING=0.5 / NORMAL=3.3

## 第一感ぶれ（first_impression_deviation）

全盤面・中盤以降（opening_boundary以降）のみ発動。

- 悪手フィルター通過後のhumanPolicy重み付き候補から**上位3位**を取り出す
- そのうち損失 `0.5 <= loss < dev_loss_max` の手があれば、損失最小の手を**確定選択**（確率的選択を行わない）
  - `dev_loss_max`: 9路=1.5目、13路・19路=2.0目
- 損失0.5未満（ほぼベスト）や上限以上の手は対象外
- 候補がなければ通常の確率的選択にフォールバック
- **デフォルトでは序盤は無効**（`current_move < opening_boundary` の手番は発動しない）
- `first_impression_deviation_opening: true` で序盤でも発動可能（試験的オプション）
- 設定: `first_impression_deviation: bool`（デフォルト false、起動時リセットなし）
- 設定: `first_impression_deviation_opening: bool`（デフォルト false）

### green_blend（第一感緑ブレンド）

`first_impression_deviation` ON 時の追加オプション。

- 条件: 第一感1位（humanPolicy最大）が緑（0 < loss < 0.5）かつスコア最善でない、かつ上位3位内に 0.5 <= loss < dev_loss_max の手がある
- 動作: `green_blend_green_ratio`の確率で緑の第一感1位、残りで偏差候補（最小損失手）を選択
  - 0.6 → 緑寄り(60/40)、0.5 → 均等(50/50)、0.4 → dev寄り(40/60)
- 条件不成立時: 既存の `first_impression_deviation` 動作（最小損失を確定選択）にフォールバック
- 設定: `first_impression_green_blend: bool`（デフォルト false）
- 設定: `green_blend_green_ratio: float`（デフォルト 0.5、選択肢: 0.4/0.5/0.6）

## パラメータ変更チェックリスト

### `OPENING_THRESHOLD` / `NORMAL_THRESHOLD` を変更する場合

- [ ] `katrain/core/ai.py` の `HumanStyleStrategy.generate_move()` 内（盤面サイズ別の条件分岐）
- [ ] `docs/ai-reference/human.md` の「悪手フィルタ閾値」テーブルを更新

### `first_impression_deviation` の動作を変更する場合

- [ ] `katrain/core/ai.py` — 損失範囲 `0.5 <= loss < dev_loss_max`（9路 1.5目、13路・19路 2.0目）や上位N位数を変更
- [ ] `katrain/core/constants.py` — `AI_OPTION_VALUES` に既に `"bool"` で登録済みか確認
- [ ] このファイルの「第一感ぶれ」節と、`docs/ai-reference/human.md` の「第一感ぶれ」テーブルを更新

### `maxVisits` を変更する場合

**Stage1/Stage2 の visits は GUI の `max_visits`（config）がそのまま実効値**（2026-08-11 判明・
dead キー除去済み）。`extra_settings` に `maxVisits` を書いても top-level（`visits` 引数＝既定
`config["max_visits"]`）に負けて効かないので、GUI の `max_visits` を変えれば Stage1・Stage2・
事後分析がすべて連動する＝「Stage1 と GUI を揃える」は構造的に常時成立。特定クエリだけ
visits を変えたいときは `request_analysis(..., visits=N)` を**引数で**渡す（Jigo Stage1 の
`visits=1` がその例）。

| 場所 | 実効値 | 役割 |
|------|--------|------|
| KaTrain GUI → `C:\Users\iwaki\.katrain\config.json` `max_visits` | 1000 | 事後分析・Stage1・Stage2 すべての実効 visits |
| `katrain/core/ai.py` Jigo Stage1 `visits=1`（引数） | 1 | humanPolicy 取得のみ（例外的な明示指定） |
| `katrain/KataGo/analysis_config.cfg` 51行目（**パッケージ側**。エンジンが実際に読むのはこちら） | 500 | デフォルト値（明示指定のないクエリのみ） |

エンジンが読む cfg は `config.json` の `engine.config` が解決する**パッケージ側** `katrain/KataGo/analysis_config.cfg` で、`C:\Users\iwaki\.katrain\analysis_config.cfg` は**参照されない**。個々のクエリは毎回 `maxVisits` を明示送信するため、cfg 側のデフォルト値が効く場面は明示指定のないクエリに限られ限定的。

- [ ] KaTrain GUI「エンジン設定 → 分析時の最大探索手数」→「設定を更新」（Stage1/2 も連動）
- [ ] `katrain/KataGo/analysis_config.cfg` — `maxVisits = XXX`（パッケージ側。`C:\Users\iwaki\.katrain\analysis_config.cfg` を編集しても反映されない）

## デバッグ有効化手順

```
C:\Users\iwaki\.katrain\config.json の "debug_level": 0 → 1 に変更
python -m katrain で起動
確認後 debug_level を 0 に戻す
```
