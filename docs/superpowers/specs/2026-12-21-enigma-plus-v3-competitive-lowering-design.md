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
