# 難解＋（13路・19路）第3世代：接戦維持・準一本道解放・ヨセ余剰消費 実装設計書（2026-12-21）

> 状態: 📝 設計済み・実装待ち  
> 対象: `katrain/core/ai.py`（`Enigma9Strategy` / `EnigmaDeficitMixin` / `Enigma13PlusStrategy` / `Enigma19PlusStrategy`）、`katrain/core/constants.py`（既存キーの選択肢拡張のみ）、ユーザーローカル設定 `C:\Users\iwaki\.katrain\config.json`  
> 前提 spec: [`2026-12-21-enigma-plus-v2-core-logic-design.md`](./2026-12-21-enigma-plus-v2-core-logic-design.md)（§11 Task 5 計測結果）  
> 制約: **新規 GUI 設定キー追加 0 個**（`GridLayout` 上限維持）／**`_report_lowering_active()` ON 時のみ有効**（パッケージ既定 `katrain/config.json` の OFF 挙動はビット同一）

---

## 1. 背景と前提条件の転換（ユーザーの意思決定）

第2世代（`2026-12-21-enigma-plus-v2-core-logic-design.md` §11）では、以下の品質・速度目標を達成した。

- 罠破壊の大幅削減（緩和後 `TRAP_KEEP` 基準で 13路 `13→3`、19路 `35→9`）
- 序盤の劣勢（`opening_deficit`）での受けやすい甘い損手の追放（`find_hp >= 0.50` が 13路 `38→3`、19路 `39→3`）
- 劣勢演出の罠（`underdog`）の自然化（13路 `own_hp < 1%` が `7→0`、期待損失 `E/turn` は 13路 `1.90→1.94`・19路 `2.51→2.62`）
- 盤面監視の着手時間短縮（19路、手番構成を揃えた平均 `1.13→0.97秒`・中央値 `0.73秒`）

一方、終局評価レポートの引き下げ（§4 基準④）は**未達**に終わった。13路自己対局 24対（`calibration-data/enigma-report-lowering/v2-selfplay-13-summary-20261221.txt`）では **24勝0敗（勝率 100%・終局リード平均 +29.5目／中央値 +31.1目）** と圧勝する裏返しで、本物の `game_report` の最善手一致率は `37.6% → 39.6%`・正確度は `70.4 → 69.5` に留まった。19路の同一局面比較でも `32.4% / acc 44.3` で頭打ちとなっている。

### ユーザーの決定（2026-12-21）

1. **勝率目標の転換**: 相手は 9段相当であり、「必ず勝つ（100%必勝）」安全マージンが足枷になっているため、**勝率は 6〜7割程度まで下がって構わない**。
2. **一致率・正確度引き下げを最優先**: 明らかな異常手（`best_hp >= 0.95` のアタリ継ぎ放置等、`find_hp > 0.50` の受けやすいタダ損、`own_hp < 0.01` の超奇手）が出ない範囲で、**気にならないレベルの人間らしさ基準の緩和を許容し、最善手一致率と正確度の大幅引き下げを最優先**する。
3. **第2世代 §11.7 の保留項目のクローズ**:
   - 先読み当たり率（45% / 35%）の深掘り → **追わない**（難解手の直後は相手候補が分散するのが自然で、全体中央値 `0.73秒` で十分速い）。
   - 13路通常外しの `own_hp < 5%` の深掘り → **追わない**（`underdog` の `hp < 1%` はゼロ化済みで、13路の `1〜5%` は狭い盤の手筋帯）。

---

## 2. 実測データが示す 4 つの構造的天井（ボトルネック診断）

### 天井1: 50手（13路）／100・110手（19路）での打ち切りによる後半の圧勝化

`experiments/selfplay/20261221_1859_13-v2-new` の保存 SGF 24局を手数帯別に集計した結果は下記のとおり。

| 手数帯 | 一致数 / 手数 | 一致率 | 平均損 | `loss >= 3.5` | 終了時リード |
|---|---:|---:|---:|---:|---|
| `d < 18`（9段委譲＋1目差し替え） | 49 / 204 | 24.0% | 0.19目 | 0.0% | — |
| `18 <= d < 50`（劣勢演出＋序盤の劣勢の窓） | 113 / 384 | 29.4% | 1.18目 | 8.9% | 50手時点中央値 **`+0.5目`**（平均 `+1.8目`） |
| `50 <= d < 75`（窓終了後の中盤） | 140 / 298 | **47.0%** | 0.97目 | 9.1% | 75手時点中央値 **`+10.0目`** |
| `d >= 75`（終盤・全手数の 38%） | 264 / 540 | **48.9%** | 0.54目 | **5.6%** | 終局中央値 **`+31.1目`（24勝0敗）** |

50手までは互角付近（`+0.5目`）・一致率 `24〜29%` を維持できているにもかかわらず、50手で「劣勢演出」と「序盤の劣勢」が両方 OFF になるため、後半は圧勝モードに切り替わって一致率が `47〜49%` に跳ね上がっている。

### 天井2: 正確度式の非線形性と `opening_deficit` / ヨセ余剰の損失ロック

- **正確度式の性質**（`game_report` / `enigma_live_report`、`katrain/core/ai.py:3122-3164`）:
  `accuracy = 100 * 0.75 ** wt_loss` は `adj_weight = max(0.05, min(1.0, max(weight, pl / 4)))` を使う。そのため `0.5〜1.5目` の小損では重みが小さく正確度がほとんど下がらず、`3.5〜6.0目` 以上の難解損手で初めて `adj_weight → 1.0` となり正確度が大きく下がる。
  - 19路は `loss >= 3.5` が全手番の **`21.7%`** で `acc 44.3`。
  - 13路は `loss >= 3.5` が同一局面 **`10.6%`**（自己対局では **`5.6〜9.1%`**）しかなく `acc 69.5`。
- **`opening_deficit` の `hp` 足切り**:
  `ENIGMA_DEFICIT_MAX_LOSS_13 = 8.0` / `ENIGMA_DEFICIT_MAX_LOSS = 15.0`（`ai.py:2121-2122`）があるにもかかわらず平均損が `1.99目` に留まっている。`ENIGMA_DEFICIT_MIN_HP = 0.10` / `ENIGMA_DEFICIT_HARD_MIN_HP = 0.05`（＋ `E >= max(0.5, 0.3 * loss, best_E)`）と、`best_hp >= 0.50` 時の **`ENIGMA_DEFICIT_CLEAR_MIN_HP = 0.15`（15%未満足切り、`ai.py:2132-2133, 3063-3065, 5690`）** が、`3.5〜8.0目` 帯に存在する自然な第2・第3候補（`own_hp = 2.5〜9%`）を落としているため。
- **余剰リード・ヨセのロック**（`enigma_report_fallback_pick`、`ai.py:3278-3416`）:
  `SURPLUS_RESERVE` が 13路 `6.0目`・19路 `10.0目` を温存し、さらに `loss > 2.5` を許す唯一の経路である分岐 `(1)`（`ai.py:3358-3370`）が `E >= min_surplus_e (>= 1.0)` かつ `find_hp <= 0.25` を必須としている。穏やかな中盤・ヨセ（`report-lowering-13ud50-v2final` のヨセ残存最善手 34手中 24手が `best_E < 1.0`）では `E >= 1.0` の候補が存在せず、30目勝っていても `cap = 1.5`（分岐 4）に閉じ込められ、ヨセ正確度が `85〜88%` に張り付く。

### 天井3: `best_hp >= 0.70` の準一本道・一本道ロック（残存最善手の 66%〜78%）

- `report-lowering-13ud50-v2final-20261221.json`（577手）: `ON == best` 224手（`38.8%`）中 **148手（全手番の `25.6%`・最善手の 66%）** が `best_hp >= 0.70`。
- `report-lowering-19-task3-20261221.json`（885手）: `ON == best` 287手（`32.4%`）中 **224手（全手番の `25.3%`・最善手の 78%）** が `best_hp >= 0.70`。

内訳:
| `best_hp` 帯 | 13路（対全手番） | 19路（対全手番） | 意味 |
|---|---:|---:|---|
| `[0.70, 0.90)` | 48手（`8.3%`） | 53手（`6.0%`） | 準一本道（第2候補あり） |
| `[0.90, 0.96)` | 28手（`4.9%`） | 45手（`5.1%`） | 強い本命だが自然手あり |
| `[0.96, 1.00]` | 74手（`12.8%`） | 127手（`14.4%`） | 絶対一本道（アタリ継ぎ等） |

`[0.70, 0.96)` の合計だけで **全手番の 11.1%〜13.2%** を占める。現状は次の 3 点で凍結されている。
1. `forced_hp_guard` の GUI 選択肢上限が `0.90`。
2. `_winning_natural`（`ai.py:5201` 付近）と `_opening_natural_move`（`ai.py:3952`）が `ENIGMA9_NATURAL_FORCED_HP (0.70)` ハードコードのまま。
3. `[0.70, forced_hp_guard)` の `semi_forced` が `own_hp >= 10%`（最善手が 85〜93% を占める局面では残り全点の合計が 7〜15% しかなく数学的にほぼ不成立）かつ `E >= 0.8`（`best_E < 0.5` の非罠局面でも要求）を課している。

### 天井4: 13路ローカル設定の保守ギャップと両盤の休眠オプション

`experiments/selfplay/20261221_1859_13-v2-new/config-snapshot.json` の実設定比較では、19路が `enigma19plus_max_loss = 10.0` なのに **13路だけ `enigma13plus_max_loss = 1.5`** のままで、接戦時に `raw_loss > 1.5` の候補をプローブ前に足切りしていた。また両盤とも `close_cost_weight = 1.0 (OFF)`、`near_margin = 0.0 (OFF)`、`mid_natural_loss = 0.0 (OFF)`、`yose_natural_loss = 0.0 (OFF)` が未活用だった。

---

## 3. 設計原則と不変条件（守る一線）

- **新規 GUI 設定キー追加 0 個**: 既存キーの `AI_OPTION_VALUES`（`katrain/core/constants.py`）に選択肢を追加するのみ。`ConfigAIPopup.max_options` 変更不要、`GridLayoutException` のリスクゼロ。
- **既定 OFF のビット同一性**: ロジック変更はすべて `self._report_lowering_active()` が `True` のときのみ有効。パッケージ同梱 `katrain/config.json`（既定 `0 / 0.0 / 0.7`）は変更せず、OFF 挙動と既存テストをビット同一に保つ。
- **難解＋として守る一線**:
  1. `find_hp > 0.50`（最善手自身が `> 0.50` の場合は最善手の `find_hp` 超）の受けやすい甘いタダ損は引き続き全経路で禁止する。
  2. `own_hp < 0.01`（1%）の超奇手（`underdog` 1% 床・19路 `min_own_hp = 0.01`）および `best_hp >= 0.95` の絶対一本道（アタリ継ぎ・シチョウ受け等）は守る。

---

## 4. 4つの改修仕様（詳細設計）

### 4.1 改修1: 中盤の接戦維持（`underdog` / `opening_deficit` のヨセ前延長＋`hard_mode` の `hp` 足切り緩和）

#### (a) ヨセ前までの中盤延長
- 共通ヘルパ `EnigmaDeficitMixin._need_accuracy_drop(player)` を切り出し、`enigma_live_report` から `need_acc_drop`（`target_acc > 0` なら `live_rep is None or live_rep["accuracy"] > target_acc`、そうでなく `surplus_trap_max_loss > 0` なら `True`、それ以外は `False`）を算出して `_opening_deficit_move`・`_defer_opening_deficit_for_underdog`・`_generate_move` で共有する。
- `self._report_lowering_active()` が `True`、かつヨセ前（`not in_yose`：sticky フラグと `depth < endgame_move` の両方）、かつ `not aim_jigo` のとき:
  - `opening_deficit_until_move > 0` かつ `depth >= opening_deficit_until_move` でも、**`need_acc_drop` または `lead > target_score`** であれば `_opening_deficit_move`（および `_defer_opening_deficit_for_underdog`）の窓を閉じずに継続する。
  - ただし設定手数以降の「延長区間（`depth >= opening_deficit_until_move`）」では、負けすぎ防止のため実効値を以下に絞る（新定数）:
    - `ENIGMA_DEFICIT_EXTEND_STOP = 2.0` → 実効 `stop = min(stop, ENIGMA_DEFICIT_EXTEND_STOP)`
    - `ENIGMA_DEFICIT_EXTEND_LIMIT = 3.0` → 実効 `limit = min(limit, ENIGMA_DEFICIT_EXTEND_LIMIT)`
  - 同様に `underdog_until_move > 0` かつ `depth >= underdog_until_move` でも、`_report_lowering_active()` かつ `not in_yose` かつ `not aim_jigo` で **`need_acc_drop` または `lead > target_score`** であれば、`enigma9_underdog_window` に渡す実効 `until_move` を `max(underdog_until_move, depth + 1)` として窓を開ける（`underdog_deficit` は設定値のまま最大 `3.0` 目＝応じられても `-3.0` 目まで）。
- これにより、50手／110手以降も「相手がミスしてリードが `+2〜+10目` に増えるたび、すぐ `underdog` 罠か `hard_mode` 難解手で `[-3, +2]` 目の接戦へ引き戻す」動きがヨセ開始まで続く。

#### (b) `hard_mode=True` 時の `opening_deficit` 候補 `hp` 緩和（`3.5〜8.0目` 難解手の解放）
新定数（すべて `report_active` / `hard_mode=True` 時のみ使用。`hard_mode=False` は従来とビット同一）:
- `ENIGMA_DEFICIT_REPORT_MIN_HP = 0.04`（旧 `0.10`）
- `ENIGMA_DEFICIT_REPORT_HARD_MIN_HP = 0.025`（旧 `0.05`）
- `ENIGMA_DEFICIT_REPORT_CLEAR_MIN_HP = 0.04`（`best_hp >= 0.50` 時、旧 `0.15`。`semi_forced` 時は `ENIGMA_REPORT_SEMI_FORCED_MIN_HP = 0.03`）
- `ENIGMA_DEFICIT_REPORT_HARD_E_RATIO = 0.20`（旧 `0.30`）
- `hard()` の損失上限 `ENIGMA_DEFICIT_HARD_MAX_LOSS (6.0)` も、`hard_mode=True` では引数の `max_loss`（13路 `8.0` / 19路 `15.0`）まで広げる。
- `_opening_deficit_move` の事前抽出（`ai.py:5689-5693`）も `report_active=True` のときは以下を使い、上位 `ENIGMA_DEFICIT_PROBES (10)` 手を読む（受けやすい手は `hard_mode=True` の `find < 0.50` と `TRAP_KEEP` が落とす）:
  ```python
  min_hp = (
      ENIGMA_DEFICIT_REPORT_CLEAR_MIN_HP
      if hp_of(best_gtp) >= ENIGMA_DEFICIT_CLEAR_HP - 1e-9
      else ENIGMA_DEFICIT_REPORT_HARD_MIN_HP
  )
  ```

### 4.2 改修2: 余剰リード・ヨセの解放（安全貯金の圧縮＋難解紛れ手消費分岐 `(1b)`）

#### (a) 実効 `surplus_reserve` の圧縮
- 新定数:
  - `ENIGMA_REPORT_SURPLUS_LOW_RESERVE = 2.5`（19路）
  - `ENIGMA_REPORT_SURPLUS_LOW_RESERVE_13 = 1.5`（13路）
- `EnigmaDeficitMixin._effective_surplus_reserve(need_acc_drop, aim_jigo)` を追加し、`self._report_lowering_active() and need_acc_drop and not aim_jigo` のときは盤別の低確保ライン（13路 `1.5` / 19路 `2.5`）、それ以外は従来の `self._surplus_reserve()`（`6.0` / `10.0`）を返す。
- `_generate_move` の `enigma_surplus_cap`（`ai.py:4877`）と `_try_report_fallback`（`ai.py:3892`）の**両方**でこの実効値を渡し、追加プローブ帯と出口の確保ラインを完全一致させる。
- ヨセの `la < target` ガード（`ai.py:3344`）も、`need_acc_drop and not aim_jigo` のときは `eff_target = min(target, 1.0)` に緩和する。

#### (b) 消費率と追加プローブの拡大（束 ON 専用定数の更新）
| 定数 | 旧 | 新 |
|---|---:|---:|
| `ENIGMA_REPORT_SURPLUS_RATE` | `0.65` | `0.75` |
| `ENIGMA_REPORT_SURPLUS_YOSE_RATE` | `0.55` | `0.70` |
| `ENIGMA_REPORT_SURPLUS_PROBES` | `4` | `6` |
| `ENIGMA_REPORT_SURPLUS_HARD_HP` | `0.05` | `0.025` |

#### (c) `enigma_report_fallback_pick` への分岐 `(1b)` 追加（`ai.py:3370` 直後）
分岐 `(1)` で不成立だった場合でも、`surplus_cap > 0` かつ `loss <= surplus_cap + eps` かつ `lead_safe`（すでに共通の `e >= keep_e` と `check_easy`［`find <= max(0.50, best_find)`］、および `semi_forced` ならそのチェックを通過済み）であれば次を許可する:

```python
hp_1b_ok = hp >= 0.04 - eps or (
    hp >= ENIGMA_REPORT_SURPLUS_HARD_HP - eps
    and find <= ENIGMA_REPORT_ABS_TRAP_MAX_FIND + eps
)
find_1b_cap = 0.40 if semi_forced else 0.45
find_1b_ok = find <= max(find_1b_cap, min(ENIGMA_REPORT_EASY_FIND, best["find"])) + eps
if hp_1b_ok and find_1b_ok:
    qualifies = True
```

これにより `best_E < 1.0` の穏やかな中盤・ヨセで 10〜30目リードしているとき、`E >= 1.0` の大罠が無くても `find <= 0.45` の受けにくい自然な手へ `3.5〜10目` の余剰リードを吐き出せるようになる。

### 4.3 改修3: 準一本道・一本道ガード（`best_hp` 70%〜95%帯）の緩和とガード統一

- `katrain/core/constants.py` の `enigma13plus_forced_hp_guard` / `enigma19plus_forced_hp_guard` の選択肢に `(0.93, "93%"), (0.95, "95%")` を追加する（キー数は不変）。
- ガード参照の統一:
  - `_winning_natural` 呼び出し部（`ai.py:5201` 付近）: `guard_hp = self._forced_hp_guard() if report_active else ENIGMA9_NATURAL_FORCED_HP` とし、`forced = best_entry is not None and best_entry["own_hp"] >= guard_hp` に変更。
  - `_opening_natural_move`（`ai.py:3952`）: `guard_hp = self._forced_hp_guard() if self._report_lowering_active() else ENIGMA9_NATURAL_FORCED_HP` とし、`if best_hp >= guard_hp:` に変更。`Enigma9Strategy` 基底に `_report_lowering_active()` / `_forced_hp_guard()` が無い場合は基底に既定メソッド（`return False` / `return ENIGMA9_NATURAL_FORCED_HP`）を置くか、`getattr` で安全に参照する。
- `semi_forced`（`[0.70, forced_hp_guard)`）定数・条件の緩和（束 ON 専用定数）:
  | 定数 | 旧 | 新 |
  |---|---:|---:|
  | `ENIGMA_REPORT_SEMI_FORCED_MIN_HP` | `0.10` | `0.03` |
  | `ENIGMA_REPORT_SEMI_FORCED_LOCAL_HP` | `0.06` | `0.02` |
  | `ENIGMA_REPORT_SEMI_FORCED_MAX_FIND` | `0.35` | `0.45` |
  | `ENIGMA_REPORT_SEMI_FORCED_MIN_E` | `0.8` | `0.4` |
- さらに **`best_e < ENIGMA9_NATURAL_TRAP_E (0.5)`（最善手が罠でない手番）では `min_semi_e = 0.0`** とし、`best_e >= 0.5` のときのみ `max(ENIGMA_REPORT_SEMI_FORCED_MIN_E, semi_ratio * capped_e)` を課す（`enigma_report_fallback_pick` `ai.py:3323` と `enigma_deficit_pick` `ai.py:3055` の両方に適用）。

### 4.4 改修4: 既存 GUI 選択肢の拡張とローカル設定 `C:\Users\iwaki\.katrain\config.json` の推奨パッチ

#### `katrain/core/constants.py` の選択肢拡張（キー新設なし）
- `enigma13plus_max_loss`: `[0.5, 0.8, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 6.0]`
- `enigma19plus_max_loss`: `[0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 6.0, 8.0, 10.0]`
- `enigma13plus_surplus_trap_max_loss`: `(15.0, "15")` を追加
- `enigma13plus_target_accuracy` / `enigma19plus_target_accuracy`: `(35, "35"), (40, "40")` を先頭側（OFF の次）に追加

#### ローカル設定 `C:\Users\iwaki\.katrain\config.json` の更新表
※ パッケージ同梱 `katrain/config.json` は変更しない。

| キー末尾 | 13路（`ai:enigma13plus`）旧 → 新 | 19路（`ai:enigma19plus`）旧 → 新 |
|---|---|---|
| `max_loss` | `1.5` → **`6.0`** | `10.0`（維持） |
| `close_cost_weight` | `1.0` → **`0.5`** | `1.0` → **`0.5`** |
| `near_margin` | `0.0` → **`0.5`** | `0.0` → **`0.5`** |
| `mid_natural_loss` | `0.0` → **`1.5`** | `0.0` → **`1.5`** |
| `yose_natural_loss` | `0.0` → **`1.5`** | `0.0` → **`1.5`** |
| `natural_min_hp` | `0.1` → **`0.05`** | `0.1` → **`0.05`** |
| `underdog_deficit` | `2.0` → **`3.0`** | `3.0`（維持） |
| `underdog_probes` | `6` → **`10`** | `12`（維持） |
| `forced_hp_guard` | `0.9` → **`0.95`** | `0.9` → **`0.95`** |
| `target_accuracy` | `50` → **`45`** | `50` → **`45`** |
| `surplus_trap_max_loss` | `8.0` → **`10.0`** | `12.0` → **`15.0`** |

---

## 5. 段階的実装手順（Task A〜C）と検証・合格基準

- **Task A**: 改修2（低確保ライン＋分岐 `(1b)`＋余剰プローブ拡大）＋改修3（`forced_hp_guard` 95%＋ガード統一＋`semi_forced` 緩和）＋`constants.py` 選択肢追加＋単体テスト。旧テストで変更仕様に依存するアサーションのみ更新し、束 OFF の既存テストは無修正通過を必須とする。
- **Task B**: 改修1（`underdog` / `opening_deficit` のヨセ前延長＋延長区間ブレーキ `stop<=2.0, limit<=3.0`＋`hard_mode` `hp` 緩和）＋単体テスト。
- **Task C**: 改修4（`C:\Users\iwaki\.katrain\config.json` パッチ更新）＋KataGo 実測（KaTrain 本体を閉じた状態で実行）:
  1. **13路自己対局 24対**（`python -m katrain_debug.selfplay run --size 13 --ranks rank_5d,rank_9d --pairs 24 --seed-base 5000 --resign-model lead --resign-lead 30:30 --opp-pool opponent_pool_13.json` ＋ `v2_selfplay_acc.py`）
  2. **19路同一局面比較**（`report_lowering_stock.py --size 19`、9局 885手番）
  3. 必要に応じて 19路短局自己対局
  4. `.claude/rules/ai-parameters.md` / `.claude/rules/ai-strategies.md` / マニュアル推奨値説明 / 本設計書 `§6` 追記、および `docs/superpowers/specs/INDEX.md` の `📝 → 🟢` 更新。

### 合格基準

1. **13路自己対局 24対（vs `opponent_pool_13.json`）**:
   - `game_report` 最善手一致率: **`39.6% → 30%前後以下`**
   - `accuracy`: **`69.5 → 55以下`**
   - 勝率: **`55%〜85%`**（目安 6〜7割台、+30目圧勝の解消）
2. **19路 `report_lowering_stock.py`（9局 885手番）**:
   - ON 腕の最善手一致率: **`32.4% → 27%以下`**
   - `accuracy`: **`44.3 → 39以下`**
3. **難解＋の品質維持**:
   - `deficit` および `fallback` で `find_hp > 0.50`（最善手超）の受けやすい手が増えないこと（`find_hp >= 0.70` が数件以下）
   - `underdog` の `own_hp < 1%` が **`0`** のままであること
4. **後方互換性**:
   - パッケージ既定（束 OFF）の単体テストが 100% ビット同一で通ること。

## 6. 実装と計測の結果（2026-12-21）

### 6.1 実装と、設計からの逸れ

- **Task A**（`d2bd921f`）: §4.2・§4.3 のとおり。逸れは 3 つ。
  - 救済の find 上限 0.35 と、橋渡しの hp の特例 0.05 は旧値のまま残した（定数を分けた）。
  - 束 ON の自然な手への差し替え（`*_natural_loss`）に「受けやすい手（find > max(0.5, 最善手)）へは替えない」を足した（設計に無い）。最善手が罠でない手番の `enigma9_natural_pick` は find を見ないため。
  - 共通の選択肢のテストは、`max_loss` の候補を盤ごとに前へ足すことを許すようにした。
- **Task B**（`04e823bf`）: §4.1 のとおり。解釈を 4 つ置いた。
  - 序盤の劣勢の `hard_mode` で、はっきり受けにくい手の床を 4%（半強制帯は 3%）にした。
  - 延長区間の劣勢演出の罠は、窓を `depth + 1` に開け直して評価する。このため捨て身の罠（overdraft）より先に見る。
  - 窓が設定の手数で閉じることを前提にしていた既存テスト 4 件を、新しい挙動に合わせた（延長を切る設定 `_NO_EXTEND` と新しい hp の値）。
  - オフライン検算（`v3-taskB-offline-20261221.txt`）の在庫は、hp 5% 以上・窓の中の手番だけ。hp 2.5〜5% の効果と延長区間は数えられていない。
- **Task C**（本コミット）: 劣勢演出の罠の追加プローブ数の候補に 10 を足した。§4.4 の 13路の値（10）が候補に無かった。
  - `report_lowering_stock.py` の ON 腕は `50 / 12 / 0.9` で固定だったので、`--on TA,SURPLUS,GUARD` で指定できるようにした。lite 腕の guard は ON 腕に揃える。
  - ローカル設定は §4.4 の表のとおりに変えた。バックアップは `~/.katrain/config.json.bak-20261221-pre-v3c`。
  - 計測では他のローカル設定（序盤の劣勢・劣勢演出の罠など）も全腕に効く。このため同じ局面の比較の OFF 腕は、Task 3 の記録と同じ値にならない。ON 腕の絶対値で読む。

### 6.2 13路 自己対局 24 対（基準 1）

前の組は第2世代 Task 5 の最終版（`experiments/selfplay/20261221_1859_13-v2-new`・ローカル設定は束 50/8/0.9）。今回は `experiments/selfplay/20261221_2123_13-v3`。同じ seed（5000〜）・相手プール `opponent_pool_13.json`・5段と 9段。対の差は seed で対にしたブートストラップの 95% 区間。

| 指標 | 前 | 第3世代 | 差 [95%] |
|---|---|---|---|
| 勝率 | 100%（24-0） | 62.5%（15-9） | −37.5 [−58.3, −16.7] |
| 最終リード（AI 視点） | +29.5 | +10.2 | −19.3 |
| game_report 一致率 | 39.6% | **31.5%** | −8.0pt [−13.0, −3.5] |
| 正確度 | 69.5 | **56.9** | −12.6 [−18.0, −7.4] |
| 自分の実損失/手 | 0.82 | 1.24 | +0.42 [+0.20, +0.65] |
| 相手の実損失/手 | 1.36 | 1.45 | +0.09 [−0.30, +0.51] |
| 相手の一致率 | 28.4% | 26.6% | −1.8 |
| 50 手までの最小リード | −3.6 | −5.9 | −2.4 |

- 相手別: 5段に 9-3、9段に 6-6。勝率の 95% 区間は [42.7, 78.8]。
- 経路の回数（1 局あたり）: 序盤の劣勢 7.6→15.3、劣勢演出の罠 0.46→1.00、余剰リードの罠 1.96→0.88。
- 序盤の劣勢と劣勢演出の罠の延長区間（設定の手数 50 以降）に入った手番は 270。
- **読み方**: 一致率と正確度は大きく下がった。ただし相手の実損失は変わらないので、下げは自分の損と勝率で払った。目標（30% 前後・55 以下）にはわずかに届かない。
- **負けた 9 局の型**（`v3-selfplay-13-quality-20261221.txt`）: どれも 17〜48 手で 3 目以上の劣勢に入った。50 手以降に罠の手で 5〜10 目の実損を重ねている。
  - 着手前のリードが −2 目未満の手番は 175→593 に増えた。そこでの罠の手の実損の合計は 33→461 目（1 手 0.6→1.9 目）。
  - 切り分けは §6.9。`max_loss` 6 は 3 段の 1 つで、正確度の下げと負けの目差の大きさの主な出どころ。

### 6.3 19路 同じ局面の比較（基準 2）

実戦 9 局 885 手番（`report-lowering-19-v3-20261221.json`）。ON 腕は `45 / 15 / 0.95`。

| | Task 3 の記録（ON 50/12/0.9） | 第3世代（ON 45/15/0.95） |
|---|---|---|
| ON 腕の一致率 | 32.4% | **26.1%** |
| ON 腕の正確度 | 44.3 | **37.5** |
| on − off（一致率） | −3.6pt | −8.7pt [−11.5, −6.8] |
| on − off（正確度） | −9.7 | −16.6 |
| 窓の中（110 手まで）の on − off | +3.5pt | −1.9pt |
| 110 手以降の on − off | −15.6pt | −20.2pt |
| E/手番（on / off2） | 2.62 / 2.44 | 2.61 / 2.38 |

- リード 10 目未満の手番は ON 25.4% / 57.7、OFF 28.0% / 58.4。リード 10 目以上・110 手以降の大差の手番が下げの大半を占める。
- この 9 局は実戦で +77〜+217 目の大差になった碁。13路では第3世代で最終リードが 29.5→10.2 目に縮んだ。19路の実戦でも大差の手番は減る見込みで、この比較の下げ幅は上限寄りに読む。

### 6.4 19路 自己対局 12 局（参考・対なし）

`experiments/selfplay/20261221_2241_19-v3`。同じ組（`45 / 15 / 0.95` ほか §4.4）・seed 3500〜3511・5段と 9段・投了モデル lead 30:30。前の組との対は取っていない。

| 指標 | 値 |
|---|---|
| 勝敗 | **7-5（58%・95% 区間 [32.0, 80.7]）**・5段に 4-2・9段に 3-3 |
| game_report 一致率 | **28.9%** |
| 正確度 | **52.2** |
| 相手の一致率 | 26.2% |
| 実損失/手（自分 / 相手） | 1.41 / 1.53 |
| 手数の中央値 | 314 |
| 1 局あたり | 序盤の劣勢 34.3 回（110 手以降 6.7）・劣勢演出の罠 2.6・救済 5.3 |

- 参考: 同じ seed 3500〜3507 を 12/19 に流した実行（`20261219_2107_deficit-user25`）は 8-0・一致率 43.3%・正確度 68.7。この 8 局を対にすると第3世代は 5-3・27.0% / 51.5。ただし 12/19 の実行は第2世代も終局レポート引き下げ（束）も入る前のコードと設定なので、差の内訳は読めない（`v3-selfplay-19-pair-ref-20261221.txt`）。
- **負けた 5 局の型**（`v3-selfplay-19-quality-20261221.txt`）: 3 局は 110 手で互角〜+18 目だった（+0.7・+5.6・+18.2）。延長した序盤の劣勢と劣勢演出の罠が数十手かけてリードを削り、相手に追いつかれた。
  - 110 手から初めて 3 目の劣勢に落ちるまで（それより後の、勝率 2% で罠が 10〜22 目を払う負けた後の手番は除く）の自分の実損は、3 局の合計で序盤の劣勢 135 目（44 手）・劣勢演出の罠 70 目（10 手）・罠 53 目（22 手）。
    - seed 3500: 序盤の劣勢 54 目・罠 42 目。seed 3502: 劣勢演出の罠 50 目・序盤の劣勢 34 目。seed 3507: 序盤の劣勢 47 目・劣勢演出の罠 20 目。
  - seed 3507 は 130 手で +26 目。そこから 1 手 2 目前後の自然な損（`Deficit: played … natural`）を繰り返し、200 手で −2.5 目になった（110〜200 手の実損は自分 77 目・相手 58 目）。
  - **延長が切れなかったのは、正確度が目標 45 に届かなかったため**。延長した手番の `need_acc_drop` は、負けた局で True 163・False 5（勝った局は 69・58）。自己対局の正確度の平均は 52.2 で 45 に届かない。延長の条件のもう一方「リードが target_score を超えている」はほとんど効いていない。
  - §4.1 の設計（延長区間は 2 目の劣勢まで削る）どおりの動き。110 手以降にリードを 2 目の劣勢の線まで削ると、19路では取り返せない碁が出る。
- 勝った 7 局のうち 3 局は、110 手で −8〜−20 目から逆転した（経緯は未確認）。19路は振れ幅の大きい碁になっている。

### 6.5 品質（基準 3）

| | 序盤の劣勢 find>=0.5 | 救済 find>=0.5 | 合計 find>=0.5 | 合計 find>=0.7 | 劣勢演出の罠 hp<1% |
|---|---|---|---|---|---|
| 13路 自己対局（前→第3世代） | 0→4（打った回数 183→366） | 17→13 | 17→17 | 7→8 | 0→0 |
| 19路 同じ局面（Task 3→第3世代） | 3→6（170→280） | 3→1 | 6→7 | 2→3 | 0→0 |

- 経路ごとでは序盤の劣勢の受けやすい手が増えた。ただし打つ回数がほぼ倍なので、割合は 0→1.1%（13路）・1.8→2.1%（19路）。
- 13路の序盤の劣勢の hp<4% は 0→40 手。Task B で床を 2.5〜4% に下げた分で、劣勢演出の罠の hp<1% は 0 のまま。

### 6.6 判定

1. **13路: 未達（わずか）**。勝率 62.5% は範囲内。一致率 31.5%（目標 30% 前後）と正確度 56.9（目標 55 以下）は届かない。
2. **19路 同じ局面: 達成**（26.1% / 37.5）。下げの大半は大差の手番による。**実戦に近い自己対局では 28.9% / 52.2** で、一致率は近いが正確度は同じ局面の比較ほど下がらない（同じ局面の比較の 9 局は +77〜+217 目の大差の碁）。
3. **品質: 合計では維持、経路ごとでは序盤の劣勢の受けやすい手が増えた**（打つ回数の増加とほぼ比例）。劣勢演出の罠の hp<1% は 0。
4. **束 OFF のビット同一: 維持**。新しい分岐はすべて `_report_lowering_active()` か延長区間の条件の内側にある。`test_zero_options_are_bit_identical` ほか束 OFF の既存テストは無修正で通る（フルスイート 2977 passed・既知の `test_ai.py` 2 件のみ失敗）。

### 6.7 未解決

- **負けの原因の切り分け**: §6.9 で計測済み（2026-12-22・13路だけ）。勝率と一致率は 3 段とも同じ向きに下がるが、24 局では段ごとの配分は決まらない。正確度はコードと `max_loss` 6 が下げる。
- **劣勢のときの罠の損**: 13路で劣勢 −2 目未満の手番の罠が 1 手 1.9 目を払うのは `max_loss` 6 の効果（§6.9: 1.5 なら 24 局で 44 目・6.0 で 461 目）。劣勢の間だけ `max_loss` を絞る案は未検討（正確度の下げの大半もこの `max_loss` から来ているので、絞ると正確度が戻る見込み）。
- **19路の勝率**: 自己対局 12 局・前の組との対なし。対にした計測は未実施。
- **13路の延長区間**: ローカルの `endgame_move` が 75 なので、延長は 50〜75 手の 25 手だけ。
- **19路の延長区間**: 目標 45 は 19路の自己対局で届かない（正確度の平均 52.2）ので、延長は実質ヨセ（180 手）まで切れない。負けた局の延長した手番は `need_acc_drop` が True 163・False 5 なので、「延長を need_acc_drop の間だけに絞る」では止まらない。
  - 候補: 延長区間では序盤の劣勢の stop をリード側に置く（例: +2 目まで削ったら止める＝劣勢までは行かない）。延長区間は劣勢演出の罠だけにする。目標を届く値（50）にする。
  - 設定キーで延長だけを止める手段は無い。止めるには `opening_deficit_until_move` / `underdog_until_move` を 0（機能ごと OFF）にする。
- **勝ちを優先する組（50 / 8・12 / 0.9）の第3世代での勝率**: 13路は §6.9 の旧設定の腕で計測済み（21-3・36.8%・62.9）。19路は未計測。

### 6.8 記録

`docs/superpowers/specs/calibration-data/enigma-report-lowering/`:
- `v3-taskA-offline-20261221.txt` / `v3_taskA_offline_check.py`
- `v3-taskB-offline-20261221.txt` / `v3_taskB_offline_check.py`
- `v3-selfplay-13-pair-20261221.txt`（`v2_selfplay_pair.py`）
- `v3-selfplay-13-quality-20261221.txt` / `v3_selfplay_quality.py`（経路ごとの質・リードの帯ごとの実損・負けた局の推移）
- `report-lowering-19-v3-20261221.json` / `v3-19-stock-agg-20261221.txt` / `v3-19-stock-stats-20261221.txt`
- `v3-selfplay-19-extension-20261221.txt` / `v3-selfplay-13-extension-20261221.txt` / `v3_selfplay_extension_check.py`（延長した手番の need_acc_drop と、リードを手放すまでの経路ごとの実損）
- `v3-selfplay-13-split-pair-20261222.txt` / `v3-selfplay-13-split-quality-20261222.txt` / `v3-selfplay-13-split-extension-20261222.txt`（§6.9 の切り分け。`v2_selfplay_pair.py` に `--old-arm` / `--new-arm`、`v3_selfplay_quality.py` に `--arm` を足した）
- `v3-selfplay-19-quality-20261221.txt`（19路の経路ごとの質・リードの帯ごとの実損・負けた局の推移）／ `v3-selfplay-19-pair-ref-20261221.txt`（同じ seed 3500〜3507 の 12/19 の実行との対＝コードも設定も違う参考）

自己対局の実行ディレクトリ: `experiments/selfplay/20261221_2123_13-v3`、`experiments/selfplay/20261221_2241_19-v3`、`experiments/selfplay/20261222_0004_13-v3-split`（OLDCFG / ML15）

### 6.9 13路 負けの原因の切り分け（2026-12-22）

§6.2 の差はコード（Task A/B）と設定（§4.4）を同時に変えたもの。第3世代のコードのまま腕を 2 本足して 13路で切り分けた（`experiments/selfplay/20261222_0004_13-v3-split`）。同じ seed 5000〜5023・相手プール・投了モデル。

- **OLDCFG**: 第3世代のコード×旧ローカル設定（§4.4 で変えた 11 項目を旧値へ）。前の版（第2世代 Task 5）の腕と設定が完全に一致することを run.json で確認した。
- **ML15**: 第3世代の設定のうち `max_loss` だけ 1.5（6.0 の前の値）。

| 腕（13路・24 局） | コード | 設定 | 勝敗 | 一致率 | 正確度 | 自分の実損失/手 | 相手の実損失/手 |
|---|---|---|---|---|---|---|---|
| 前の版 | 第2世代 | 旧 | 24-0 | 39.6% | 69.5 | 0.82 | 1.36 |
| OLDCFG | 第3世代 | 旧 | 21-3 | 36.8% | 62.9 | 0.95 | 1.36 |
| ML15 | 第3世代 | 第3世代（max_loss 1.5） | 18-6 | 34.2% | 65.8 | 0.96 | 1.35 |
| 第3世代 | 第3世代 | 第3世代 | 15-9 | 31.5% | 56.9 | 1.24 | 1.45 |

seed で対にした差（95% 区間・`v3-selfplay-13-split-pair-20261222.txt`）:

| 段階 | 勝率 | 一致率 | 正確度 | 印 |
|---|---|---|---|---|
| コード（前の版→OLDCFG） | −12.5 [−29.2, 0] | −2.7 [−7.7, +2.3] | **−6.6** [−12.6, −0.4] | 序盤の劣勢 7.6→13.5 回/局・余剰リードの罠 2.0→3.8 回/局（延長と低い確保ライン） |
| max_loss 以外の設定（OLDCFG→ML15） | −12.5 [−33.3, +8.3] | −2.7 [−6.1, +0.9] | +2.9 [−3.5, +9.4] | 50 手までの最小リード −2.8→−5.0（有意）・劣勢 −2 目未満の手番 213→415 |
| max_loss 1.5→6.0（ML15→第3世代） | −12.5 [−37.5, +12.5] | −2.7 [−6.4, +1.1] | **−8.9** [−13.7, −4.2] | 自分の実損失 +0.27/手（有意）・余剰リードの罠 4.2→0.9 回/局・劣勢 −2 目未満の手番の罠の損 44→461 目 |

- **読み方**: 勝率と一致率は 3 段とも同じ向きに下がる（一致率はどの段も −2.7pt 前後）。ただし 24 局では、段ごとの勝率と一致率の差はどれも 0 をまたぎ、9 敗をどの段にどれだけ配るかは決まらない（有意なのは 3 段の合計 −8.0pt・−37.5%）。段ごとに有意なのは、正確度のコード −6.6 と `max_loss` −8.9、自分の実損失の `max_loss` +0.27、50 手までの最小リードの `max_loss` 以外の設定 −2.2。
  - 正確度の下げはコード（−6.6）と `max_loss` 6（−8.9）から来る。`max_loss` 以外の設定（`close_cost_weight` 0.5・`near_margin` 0.5・中盤とヨセの自然な手 1.5・`natural_min_hp` 5%・劣勢演出の罠の劣勢 3 目と追加プローブ 10・束 45/10/0.95）は、一致率は他の段と同じくらい下げ（−2.7pt・0 をまたぐ）、劣勢の手番を倍にした。正確度は下げていない（+2.9・0 をまたぐ）。
  - 相手の実損失はどの段階でも変わらない（1.35〜1.45）。
- **`max_loss` 6 の印**: 劣勢 −2 目未満の手番の罠の損は 24 局で前の版 33・OLDCFG 46・ML15 44・第3世代 461 目（`v3-selfplay-13-split-quality-20261222.txt`）。`max_loss` 6 で、劣勢の碁の罠が 1 手 0.4→1.9 目を払うようになった。
  - 負け方も変わる。ML15 と OLDCFG の負けは −2〜−10 目、第3世代の負けは −4〜−30 目。
  - 余剰リードの罠が 4.2→0.9 回/局に減るのは、`max_loss` 6 で通常の罠の経路が大きい罠を先に拾うためと見られる（未確認）。
- **勝ちを優先する組の第3世代での値**: OLDCFG が 13路の「勝ちを優先する組」（50/8/0.9 ほか旧設定）を第3世代のコードで打った値になる（21-3・36.8%・62.9）。ヘルプとマニュアルの推奨値の説明をこの値に直した。
- **次に測る腕（未計測）**: 切り分けは 1 本の道筋だけ。`max_loss` は第3世代の他の設定の上でしか測っていない。第3世代のコード×旧設定＋`max_loss` 6 の腕は未計測。段ごとの差を単純に足すと 18 勝前後・一致率 34% 前後・正確度 54 前後になるが、これは推奨ではない（足し算が成り立つかも未確認）。
