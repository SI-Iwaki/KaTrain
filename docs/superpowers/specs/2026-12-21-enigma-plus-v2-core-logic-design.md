# 難解＋（13/19路）第2世代コアロジック刷新 実装設計書
（擬装自然度スコア・難解劣勢統合・余剰リード連続消費・罠破壊ゼロ化・先読み完全同期）

状態: 🟢 Task 1〜4 実装済み・Task 5 計測済み（2026-12-21。結果とまとめは §11。一致率を下げる目標〈§4 ④〉は未達）
対象: `ai:enigma13plus` / `ai:enigma19plus`（`katrain/core/ai.py`・`EnigmaDeficitMixin`・`_report_lowering_active()` ON 時のみ有効）
段階的実装プラン: `docs/superpowers/plans/2026-12-21-enigma-plus-v2-core-logic.md`（Task 1〜Task 5・1タスクずつ独立に検証・コミット可能）
基準コミット: `7eeef06a`
関連 spec: `2026-12-21-enigma-report-lowering-design.md` / `2026-12-19-enigma-opening-deficit-design.md` / `2026-12-17-enigma-natural-floor-design.md` / `2026-12-17-enigma-best-reduction-design.md` / `2026-11-17-enigma-underdog-design.md` / `2026-12-20-enigma-opening-fast-design.md`

---

## 0. 作業前の必読ルールと絶対不変条件

作業前に `.claude/rules/ai-strategies.md`、`.claude/rules/ai-parameters.md`、`docs/superpowers/specs/2026-12-21-enigma-report-lowering-design.md` を確認すること。

### 絶対不変条件（既存テストと後方互換性の保護）
1. **同梱既定値（OFF）でのビット同一性**:
   - 新規の挙動変更はすべて `self._report_lowering_active()` が `True` のとき（＝ `target_accuracy > 0` または `surplus_trap_max_loss > 0` または `forced_hp_guard > 0.70`）にのみ有効化すること。
   - パッケージ `katrain/config.json` の既定値（`0 / 0.0 / 0.7`）では、既存の `enigma9 / 13 / 19` および `enigma9plus / 13plus / 19plus` の全単体テスト（`tests/test_ai_enigma*.py`）が1ビットの狂いもなく従来どおり通ること。
   - **GUI設定キーは新設しない**（既に19路＋は39項目あるため、スライダーを増やさず既存の `_report_lowering_active()` 束の内部ロジック高度化として実装する。`EnigmaDeficitMixin.DEFICIT_DEFAULTS` の3キー構成も `test_ai_enigma_opening_deficit.py` が厳密検査しているため変更しないこと）。
2. **ローカル設定の扱い**:
   - `C:\Users\iwaki\.katrain\config.json` は既に `13plus`（`50 / 8.0 / 0.9`）・`19plus`（`50 / 12.0 / 0.9`）で ON になっている。`winning_natural_lead` が `10.0` で残っている点についても、`report_active` 時はコード側で罠保持ガードを掛けるため設定変更なしで安全に動作させること。
3. **既存ログプレフィックスの保存（ハーネス互換）**:
   - `report_lowering_stock.py` および `parse_enigma.py` がログ文字列で着手経路を分類しているため、既存のログプレフィックス（`Report fallback: played` / `Terminal swap: played` / `Deficit swap: played` / `Deficit: played` / `Natural: played` / `Deviate: played` / `Gamble: played` / `Underdog: played` / `Overdraft: played` / `Near: played`）を変更・削除しないこと。
4. **CRLF・未整形ファイルの外科的編集**:
   - `katrain/core/ai.py` は CRLF・black 未整形の1万行超ファイルであるため、差分のみを外科的に編集すること（**`black` 等でファイル全体を再整形しない**。PostToolUse フックがある場合は python の CRLF パッチスクリプト経由で書き換えること）。
5. **やってはいけないこと**:
   - `analysis_config.cfg` や `katago.exe` を編集しない。
   - Stage 1（humanSL付き）の `scoreLead` を損失判定に使わない（必ず子局面クリーン500vプローブの検証値を使う）。
   - ログファイルを全文 Read しない。

---

## 1. 背景と実戦データ分析（5つの構造的問題）

直近の計測データ（19路実戦9局885手番・13路実戦11局577手番、`calibration-data/enigma-report-lowering/report-lowering-{19,13}-20261221.json` の `on` 腕）を着手経路別に分解した結果:

| 着手経路（19路 / 13路） | 手番数 | 平均 `E`（対最善 `best_E`） | 平均 `find`（対最善） | 受けやすい手（`find >= 0.50`） | 低自然度（`hp < 5%` / `< 2%`） | 罠破壊（`best_E >= 1` で `E < 0.7 * best_E`） |
|---|---|---|---|---|---|---|
| **通常の罠 `trap`** | 298 / 156 | 3.37 (1.64) / 3.09 (1.13) | 0.11 / 0.14 | 15 / 10 | **143 (48%)** / **80 (51%)**（`<2%`: 60 / 58） | 3 / 2 |
| **序盤の劣勢 `deficit`** | 218 / 129 | 1.92 (0.66) / 1.09 (0.49) | 0.24 / **0.34** | **39 (18%)** / **40 (31%)** | 0 / 0 | **16** / **6** |
| **レポート出口 `fallback`** | 52 / 34 | 3.27 (3.41) / 2.08 (2.40) | 0.09 / 0.23 | 2 / 6 | 0 / 0 | **6** / **6** |
| **自然差し替え `natural`** | 28 / 18 | **0.63 (1.90)** / **0.44 (1.48)** | **0.34 (0.23)** / 0.44 | 4 / 5 | 0 / 0 | **15 (54%)** / **5 (28%)** |
| **劣勢演出の罠 `underdog`** | **1** / 0 | 6.73 (0.30) / — | 0.01 / — | 0 / 0 | 1 / 0 | 0 / 0 |

### 問題①：`own_rare` が人間らしい罠を罰し、AI臭い低確率手を優遇している＋`reply_rare` の0.4目蜃気楼
- `katrain/core/ai.py:2716-2731` の `enigma9_net_score` は挑戦者どうしの競争で `own_rare = max(0, 1 - own_hp / 0.25)` を加点しており、消費モード（`cost_weight = 0.1〜0.3`）では最大 `+1.0 net`（3〜10目相当）のボーナスが低 `hp` 手に乗る。結果として自然さの床 ON 後でも通常の罠の約半数（19路48%・13路51%）が `own_hp < 5%`（13路では37%が `2%` 未満）。
- 実戦ログの実現収支（`2026-12-17-enigma-natural-floor-design.md` §4.2）でも低 `hp` ほど払いすぎで、`own_hp >= 25%` の罠が最も相手を崩している（`+1.23` 目/手）。
- `find_hp <= 0.25` でも `E < 0.60`（90%の応手が0.4目損止まり）の小技（13路全候補の9.0%）に `reply_rare` が最大 `+1.0 net` 乗り、13路の外しの5.8%が微差小技に目数を払っている。
- **反実仮想検算**（`calibration-data/enigma-natural-floor/e19.json` 401手番・`e13.json` 978手番）: 挑戦者を擬装自然度ボーナス（重み0.4）へ反転すると、`E`（19路 `2.38 → 2.37`・13路 `1.48 → 1.47`）・`find`（`0.20`, `0.26`）・外し率（19路 `57.9% → 56.1%`・13路 `56.4% → 54.8%`）を維持したまま、`own_hp < 5%` が13路 `42.4% → 22.8%`（`<2%`: `16.3% → 7.8%`）・19路 `40.5% → 28.4%` へ激減し、19路実戦でユーザーが手動差し替えした不自然手 `6/6` 件を別手へ解消、平均損失も `0.65 → 0.57` 目へ改善。

### 問題②：`opening_deficit` が受けやすい損手を打ち、かつ `underdog` を餓死させている
- `katrain/core/ai.py:4242` で `_opening_deficit_move` が最優先で走るため、19路で `underdog_until_move = 100` が ON でも885手番中 `underdog` の発火は1回だけ（`deficit` が先に218手番を占有）。
- `katrain/core/ai.py:2912-2931` の `enigma_deficit_pick` は `own_hp >= 10%` なら `find` を一切見ず `loss + 0.5 * E` で選び、`best_E < 2.0` なら中罠も潰す。結果として13路 `deficit` の31%（40/129手）・19路の18%（39/218手）が `find >= 0.50`。直前に相手が大悪手（`+11.3` 目）を打った直後に `A12`（`loss = 11.7, E = 0.11, find = 0.94`）へ手抜きする例（`game_20261220_022403` d=82）も発生。
- **反実仮想検算**（`calibration-data/enigma-opening-deficit/deficit-swap-stock-real-20261220.json` 184手番・`deficit-swap-stock-13-real-20261220.json` 335手番、`hard_deficit_v2`）:
  - 19路: 発火 `60 → 59` 回・平均損 `2.83 → 3.39` 目・**平均 `E` `1.60 → 2.56`（+60%）**・**平均 `find` `0.29 → 0.13`**・`find >= 0.70` `9 → 0` 件・`find >= 0.50` `12 → 2` 件・罠破壊 `5 → 0` 件。
  - 13路: **平均 `E` `1.14 → 1.68`（+47%）**・**平均 `find` `0.36 → 0.17`**・`find >= 0.70` `26 → 0` 件・`find >= 0.50` `44 → 1` 件（98%消滅）・罠破壊 `8 → 0` 件。

### 問題③：旧層 `_winning_natural` と `report_fallback` の罠破壊抜け穴
- `katrain/core/ai.py:4911-4942`: `report_fallback` が見送った直後に `_winning_natural`（`trap_e = math.inf`）が走り、19路28手番で平均 `best_E = 1.90` を `E = 0.63` へ下げている（54%の15手番が罠破壊）。
- `enigma_report_fallback_pick` の `0.6 * min(best_e, 4.0)` が緩く、19路9手・13路10手で `E < 0.7 * best_E`（`2026-12-21-enigma-report-lowering-design.md` §6）。
- 両経路を `best_E >= 0.5` で `0.70 * best_E`（頭打ち撤廃）へ統一すれば罠破壊は19路 `21 → 0` 件・13路 `11 → 0` 件。

### 問題④：大差・ヨセで余剰リード消費を止める3つのブレーキ
- 13路では `lead 10〜20` で最善手一致率 `25.0% / acc 53.3` なのに、`lead 20〜50` で `57.3% / acc 72.0`（ヨセ全体 `50.4% / acc 89.4`）へ跳ね上がる逆転が発生（`report-lowering-13-20261221.txt`）。
  1. `in_yose` で `cap = max_loss`（13路 `1.5` 目）へ縮小し、`enigma9_admissible(..., cap=1.5)` が有力な罠候補をプローブ前に全廃棄（例: 19路 `145833` d=188 リード `+78.8` の `J19`：`own_hp=72%, loss=4.2, E=6.30 > best 5.26, find=0.0%` も取りこぼし）。
  2. `katrain/core/ai.py:3078-3079` の `if not need_acc_drop: surplus_cap = min(surplus_cap, 2.5)` により、`acc <= 50` 到達後（19路の35%の手番）に一致率引き下げ用の `2.5〜12` 目帯の罠まで一斉封鎖。
  3. 消費率 `0.30 / 0.35` と固定上限（`12.0 / 8.0`）・候補注入 `top_k=4` が過剰な二重ブレーキになっている（例: 13路リード `+13.85` の `D12`：`loss=7.8 → 残り+6.05, E=6.09 > best 5.63, find=10%` が `2.35` 目制限で除外）。
- **反実仮想検算**（`calibration-data/enigma-opening-deficit/extend-stock-{19,13}-20261220.json`、`unified_surplus_v2`）: 罠破壊 `0` 件・19路最小残リード `+11.1` 目を維持したまま、`acc <= 50` 到達後の外し数が `173 → 255` 手に回復し、平均 `E` が19路 `4.09 → 4.51`・13路 `2.54 → 2.97` へ上昇、平均 `find` が19路 `0.06`・13路 `0.11` へ鋭化。

### 問題⑤：先読み（Ponder）呼び忘れと確定廃棄プローブによる速度悪化
- `2026-12-21-enigma-report-lowering-design.md` §5 で難解（赤）手番が中央値 `0.30 → 0.50` 秒（最大 `1.0 → 2.2` 秒）に悪化していた原因3点:
  1. `_opening_deficit_move`（`ai.py:5275`）と `_deficit_swap`（`ai.py:5298`）で `_start_ponder` が未呼び出し（19路 235/885=26.6%、13路 142/577=24.6% が直後手番コールド）。
  2. `_ponder_worker` の `issue_wave2`（`ai.py:4010-4044`）が `enigma_inject_human_candidates` の注入候補（4〜6手）と親 `humanSL`（8v）を温めていない。
  3. `_opening_deficit_move`（`ai.py:5219`）が `best_hp >= 0.50` の手番でも `own_hp = 5〜15%` を500vプローブして直後に確定廃棄している。

---

## 2. 実装する5つの改修（段階的タスクの正本）

推奨実装順は **Stage 1（改修4＋改修3）→ Stage 2（改修1）→ Stage 3（改修2）→ Stage 4（改修5）→ Stage 5（統合実測・文書更新）**。手順チェックリストは `docs/superpowers/plans/2026-12-21-enigma-plus-v2-core-logic.md` を参照。

### 改修1：中核スコア式の転換 — 挑戦者の `own_rare` 廃止→「擬装自然度ボーナス」＋`reply_rare` の威力重み付け（Plan: Task 2）

**目的**: 通常の罠（`Deviate`）の約半数を占めていた `own_hp < 5%`（AI臭い不自然手）を半減させ、9段が自然に打つ手でありながら相手が正しく受けにくい「擬装された本物の罠」を選ばせる。同時に `E < 0.6` の0.4目小技に対する `reply_rare` 過大加点を防ぐ。

1. **定数追加**（`katrain/core/ai.py` の `ENIGMA_REPORT_*` ブロック）:
   ```python
   ENIGMA_REPORT_W_DECEPTIVE_NAT = 0.45     # report_active 時に own_rare の代わりに挑戦者へ与える擬装自然度ボーナス重み
   ENIGMA_REPORT_NAT_HP_REF = 0.20          # 擬装自然度が飽和する 9段 humanPolicy（20%以上で満額）
   ENIGMA_REPORT_REPLY_RARE_E_REF = 1.0     # reply_rare を満額与えるのに要る最小 E（0.4目小技の過大評価防止）
   ENIGMA_REPORT_FIND_GATE_START = 0.50     # 擬装自然度を減衰させ始める find_hp（0.50→0.85 で 1→0）
   ```
2. **純関数 `enigma9_deceptive_natural_score` の新設**:
   - `report_active=False` のときは従来の `enigma9_net_score` を一切変更せずそのまま呼ぶ（ビット同一）。
   - `report_active=True` のときのスコア式:
     - `best_gtp` には自然度ボーナスも珍しさボーナスも付けない（純粋な `E + eff_reply_rare`）。
     - `eff_reply_rare = w_reply * enigma9_rarity(reply_findability) * min(1.0, max(0.25, e_punish / ENIGMA_REPORT_REPLY_RARE_E_REF))`
       （※ `E < 1.0` の微差小技では `reply_rare` を `0.25〜1.0` に比例減衰させ、`E >= 1.0` の本物の罠では従来どおり `1.0` 倍）。
     - 挑戦者（`gtp != best_gtp`）かつ `not in_yose` のとき、`own_rare` の代わりに **擬装自然度項** を加える:
       - `nat_gate = 1.0 if reply_findability <= ENIGMA_REPORT_FIND_GATE_START else max(0.0, (ENIGMA9_OWN_RARE_FIND_FADE - reply_findability) / (ENIGMA9_OWN_RARE_FIND_FADE - ENIGMA_REPORT_FIND_GATE_START))`（`0.50` 以下は `1.0`、`0.50→0.85` で線形減衰、`0.85` 以上は `0.0`）。
       - `nat_term = ENIGMA_REPORT_W_DECEPTIVE_NAT * locality * nat_gate * min(1.0, max(0.0, own_hp) / ENIGMA_REPORT_NAT_HP_REF)`
     - `net = e_punish + eff_reply_rare + nat_term - cost_weight * max(0.0, loss)`
3. **盤面監視の「罠」輪マークの精度向上**:
   - `report_active=True` のとき、通常の外し・差し替えの `self.ring_decision["trap"]` 判定（`ai.py:3630, 4872, 4935, 4976, 5299`）を `(delta_e >= TRAP_MIN_DELTA_E and chosen_find < 0.50) or (chosen_e >= ENIGMA_REPORT_ABS_TRAP_E and chosen_find <= ENIGMA_REPORT_ABS_TRAP_MAX_FIND)` とし、`find >= 0.50` の受けやすい手に「罠」マークが出ないようにする（`report_active=False` は従来どおり）。

---

### 改修2：「劣勢演出の罠 (`underdog`)」と「序盤の劣勢 (`opening_deficit`)」の優先順統合＋受けやすい損手の追放（Plan: Task 3）

**目的**:
- ① ユーザーが両方 ON にしたとき、まず本物のハイリスク罠 `underdog` を優先判定し、`underdog` が無い手番でのみ `opening_deficit` を使う（現状885手番中1回に餓死していた `underdog` を本来の頻度へ復活させる）。
- ② `enigma_deficit_pick` から `find >= 0.50` の「受けやすい甘い損手」（13路で31%・19路で18%混入）と `1.0 <= best_E < 2.0` の罠破壊を一掃する。

1. **パイプライン順序の再編（`report_active=True` 時）— `_defer_opening_deficit_for_underdog` による安全判定**:
   - `ai.py:4242` で `underdog` ロジックを複製せず、`EnigmaDeficitMixin._defer_opening_deficit_for_underdog(self, player) -> bool`（基底は `return False`）を定義し、次の **6条件をすべて満たすときのみ `True`** を返す:
     1. `self._report_lowering_active()` が `True`
     2. `ENIGMA_DEFICIT_START <= self.cn.depth < int(self._setting("opening_deficit_until_move") or 0)`
     3. `not enigma9_opening_handoff(self.cn.depth, self._setting("opening_humanstyle_moves"))`（9段委譲窓 `depth < opening_humanstyle_moves` は高速・従来どおり維持）
     4. `not bool(getattr(self.game, f"_{self.KEY_PREFIX}_endgame", False))` かつ `self.cn.depth < int(self._setting("endgame_move"))`
     5. `lead > -float(self._setting("opening_deficit_stop"))`（`lead` は `self.cn.analysis["root"]["scoreLead"] * sign`、`None` や `cands` 空・`pass` は `False`）
     6. `enigma9_underdog_window(depth, under_until, under_deficit, False, lead, cap_est, large_cap, min(target, ENIGMA9_UNDERDOG_UPPER))` が `None` でない（`cap_est` は `enigma9_spending_plan` で算出）
   - これにより `under_until == 0`、`lead <= 0`、`lead - ceiling >= 0` など `underdog` 窓が閉じている手番では、従来どおり `ai.py:4242` で即座に `_opening_deficit_move` が走り、不要なショートリストのプローブを増やさない。
   - `deferred_deficit = True` の手番では:
     - `underdog` 判定で `o_pick is not None` なら `underdog` を優先採用する。
     - `underdog` が不発（`o_pick is None`）のとき（`ai.py:4815` 直後・`gamble` / `Deviate` より前）と、プールが空の早期出口（`ai.py:4601`・`_deficit_swap` より前）で `self._opening_deficit_move(player)` を呼び出す。
2. **キャッシュ再利用と `getattr` 安全性（既存直接呼び出しテストの保護）**:
   - `_opening_deficit_move` は `report_active=True` のとき、まず `getattr(self, "_turn_parent_hp", None)` を再利用（無ければ `"Deficit hp"` を実行して `setattr(self, "_turn_parent_hp", stage_hp)`）し、子局面プローブも `getattr(self, "_turn_probe_cache", None)` を参照して未プローブの `gtp` だけ `_probe_children` に渡してからキャッシュを更新する（重複クエリ0本）。
   - `tests/test_ai_enigma_opening_deficit.py::TestHook` は `_generate_move` を経由せず `s._opening_deficit_move("W")` を直接呼ぶため、`_turn_parent_hp` / `_turn_probe_cache` へのアクセスはすべて `getattr` / `setattr` で行い、`AttributeError` を絶対に起こさないこと。
3. **`_opening_deficit_move` の確定廃棄プローブ削減と `report_active=False` ビット同一性**:
   - `report_active=False` のときは `"Deficit hp"` クエリラベルおよびプローブ前の足切り下限 `ENIGMA_DEFICIT_HARD_MIN_HP`（`0.05`）を一切変更しない（`TestHook::test_guard_is_logged_and_falls_to_the_next_move` を完全保護）。
   - `report_active=True` のときのみ、`best_hp >= ENIGMA_DEFICIT_CLEAR_HP`（`0.50`）ならプローブ前の足切り下限を `ENIGMA_DEFICIT_CLEAR_MIN_HP`（`0.15`）に引き上げて上位 `ENIGMA_DEFICIT_PROBES`（10手）を選ぶ（`enigma_deficit_pick` の 2929 行で 100% 捨てられる `0.05〜0.15` 帯の無駄な 500v プローブを削減）。
4. **`enigma_deficit_pick` の難解度重み付き選択（`hard_mode: bool = False` 引数を追加、`report_active=True` のとき `hard_mode=True` を渡す）**:
   - `hard_mode=False`（既定）は現行コードと1行も違わずビット同一（既存の `test_ai_enigma_opening_deficit.py` を完全保護）。
   - `hard_mode=True` のときの規則:
     - **中〜強罠の保護**: `best["e"] >= 2.0` は従来どおり見送り。さらに `1.0 <= best["e"] < 2.0` の手番では、`c["e"] >= 0.70 * best["e"] - eps` かつ `c["find"] <= max(0.35, best["find"] + 0.05) + eps` を満たす候補だけを残す（最善手の中罠を甘い損手で潰さない）。
     - **受けやすい甘い損手の除外（「受けやすい損な手で劣勢を作らない」の徹底）**:
       - 第1優先プール `hard_ok`: `ok` のうち、`(c["find"] < 0.50 or c["e"] >= 1.5)` かつ `not (c["loss"] >= 1.5 and c["find"] >= 0.50 and c["e"] < 1.5)` を満たす手。
       - `hard_ok` が非空なら、**応手難解度重み付き劣勢スコア** 最大の手を選ぶ:
         ```python
         score(c) = c["loss"] * (1.0 - 0.70 * min(1.0, c["find"])) + 0.90 * c["e"]
         ```
       - `hard_ok` が空 かつ `best["e"] < 0.8` の手番に限り、第2優先プール `mild_ok`（`c["loss"] <= 2.5` かつ `c["find"] < 0.50`）から `c["e"] + 0.5 * c["own_hp"] - 0.5 * c["find"]` 最大の手を選ぶ。どちらも空なら `(None, guarded)` を返して通常罠探索へ委ねる。

---

### 改修3：大差・ヨセの余剰リード連続消費の解放（13路リード20目超の一致率逆転解消）（Plan: Task 1）

**目的**:
- 13路でリード20目以上あるのにヨセ突入と同時に `cap = 1.5` 目へ閉じて一致率が57.3%に跳ね上がっていた構造ブレーキと、`live_acc <= target_accuracy` 到達後に `surplus_cap` が `2.5` 目に閉じて一致率引き下げまで止まっていたブレーキを解除する。

1. **定数追加／変更**:
   - `ENIGMA_REPORT_SURPLUS_RATE = 0.65`（旧 `0.35`）
   - `ENIGMA_REPORT_SURPLUS_YOSE_RATE = 0.55`（旧 `0.30`）
   - `ENIGMA_REPORT_SURPLUS_PROBES = 4`（`(cap, surplus_cap + 1.0]` 帯から `Reserve` として追加プローブする最大数）
2. **余剰上限の算出ヘルパー `enigma_surplus_cap(lead, surplus_max_loss, surplus_reserve, *, in_yose=False, cap=None, aim_jigo=False)` の抽出**:
   - `lead is None` または `surplus_max_loss <= 0` または `lead - surplus_reserve <= eps` なら `0.0`。
   - `surplus = lead - surplus_reserve`:
     - 圧勝時の緩やかな天井スケール: `dyn_max = max(surplus_max_loss, min(1.5 * surplus_max_loss, 0.25 * surplus))`（例: 19路 `surplus_max_loss=12` なら通常12目、リード+82目以上の超圧勝時のみ最大18目まで；13路 `surplus_max_loss=8` なら通常8目、リード+54目以上で最大12目まで）。
     - 消費率: `rate = ENIGMA_REPORT_SURPLUS_YOSE_RATE if in_yose else ENIGMA_REPORT_SURPLUS_RATE`（`0.55 / 0.65`）。
     - `surplus_cap = min(dyn_max, max(2.5, surplus * rate), surplus)`。
     - `aim_jigo` かつ `cap is not None` なら `min(surplus_cap, max(0.0, cap))`。
     - **重要**: `if not need_acc_drop: surplus_cap = min(surplus_cap, 2.5)` のクランプを**撤廃**する。`need_acc_drop` は `enigma_report_fallback_pick` の `_rank(c)`（`need_acc_drop=True` なら `loss >= 3.5` に `+0.4 * min(loss, 8.0)` 加点、`False` なら `-0.35 * loss` で高効率罠を優先）の切り替えだけに使う。
3. **余剰帯の追加プローブヘルパー `enigma_surplus_probe_picks(candidates, best_gtp, taken, cap, surplus_cap, own_hp_of, min_wr, k=ENIGMA_REPORT_SURPLUS_PROBES)` の新設**:
   - 対象: `gtp != best_gtp and gtp != "pass" and gtp not in taken and cap < loss <= surplus_cap + 1.0` かつ `(wr is None or wr >= min_wr)` かつ `own_hp_of(gtp) >= ENIGMA_REPORT_SURPLUS_HARD_HP (0.05)`（`enigma_report_fallback_pick` を通過できない `< 5%` 候補に 500v プローブを浪費しない）。
   - 並び: `own_hp` 降順の上位半分と `loss` 等間隔から重複なしで最大 `k` 手を返す（`candidates` が空または `surplus_cap <= cap` なら `[]`）。
4. **`_generate_move` への接続（`report_active=True` 時）**:
   - `ai.py:4364`（ヨセの `if cap <= ENIGMA9_MIN_BUDGET:` 早期 return）は `lead - target <= 0.05`（接戦・劣勢）のときだけなのでそのまま維持。
   - `surplus_cap` を `ai.py:4542` より前で算出し、`enigma_inject_human_candidates` の **前** に `surplus_picks = enigma_surplus_probe_picks(...)` を呼ぶ（これにより `existing_gtps` に `surplus_picks` が含まれ、重複注入が起きない）。
   - `enigma_inject_human_candidates` の `top_k` を `lead_here is not None and (lead_here - self._surplus_reserve()) >= 6.0` のとき `4 → 6` 手に広げる。
   - プール空チェック `ai.py:4601` を `if not pool and not over_picks and not surplus_picks and not injected:` に更新する。
   - `probe_items` に `surplus_picks` を追加し、`ai.py:4677` の `verified_cap` を **`max(cap, over_win[1] if over_win is not None else 0.0, surplus_trap_max_loss, surplus_cap)`** に更新する（超圧勝時の動的 `surplus_cap` が `surplus_trap_max_loss` で切り捨てられるのを防ぐ）。
   - `surplus_extra = {c["gtp"] for c in surplus_picks}` を定義し、スコアリングループでは `c["gtp"] in surplus_extra` かつ `not over_route` の候補を `scored` に入れず **`over_cap_drop = True`（`verified_all` の `Reserve` 専用）** に振り分けることで、通常の `net` 競争を一切乱さず `enigma_report_fallback_pick` の在庫だけを補充する（特に13路ヨセ `cap=1.5, surplus_cap=8.0` で劇的に効く）。

---

### 改修4：罠破壊（`best_E >= 0.5` で `E < 0.70 * best_E`）の完全ゼロ化（Plan: Task 1）

**目的**: `2026-12-21-enigma-report-lowering-design.md` §6 で残っていた出口の `E < 0.7 * best_E` と、旧層 `_winning_natural`（`E: 1.90 → 0.63`）による罠破壊を完全にゼロにする。

1. **`enigma_report_fallback_pick` の罠保持条件の厳格化（非罠境界との両立）**:
   - `ENIGMA_REPORT_SURPLUS_E_RATIO = 0.70`（旧 `0.6`）とし、`min(best_e, 4.0)` の頭打ちを撤廃する。
   - **`best_e >= ENIGMA9_NATURAL_TRAP_E (0.5)`（罠局面）と `best_e < 0.5`（非罠局面）を明確に分ける**:
     - `best_e >= 0.5` のとき: **`min_trap_e = 0.70 * best_e`** を全分岐に厳格適用（罠破壊ゼロ）。
     - `best_e < 0.5` のとき: `enigma_deficit_swap_pick`（`ai.py:2957`）と同じ **`best_e - ENIGMA9_MIN_DELTA_E`（`best_e - 0.20`）** を下限とし、`find <= 0.50 + eps` を要求する（これにより `test_unhuman_best_rescue` の `best_e=0.30 → alt_e=0.20` のような非罠・非人間的最善手の救済を壊さずに済む）。
   - 各分岐の条件:
     - 分岐 (1) 余剰リードの罠:
       - (1a) 通常強罠: `la is None or la >= surplus_reserve - eps`（従来の `or loss <= 2.5` 抜け穴を削除して残りリード保証を厳格化）かつ `e >= max(ENIGMA_REPORT_SURPLUS_MIN_E, 0.70 * best_e) - eps` かつ `find <= max_find + eps`。
       - (1b) 平穏な大差局面（`best_e < 0.8` かつ `not semi_forced`）の余剰消化: `la is None or la >= surplus_reserve - eps` かつ `loss <= min(surplus_cap, 5.0) + eps` かつ `hp >= 0.12 - eps` かつ `find <= 0.40 + eps` かつ `e >= (0.70 * best_e if best_e >= 0.5 else best_e - ENIGMA9_MIN_DELTA_E) - eps`。
     - 分岐 (2) 橋渡し帯（`0.5 <= best_e < 2.0`）: `bridge_e_ok = e >= max(0.5, 0.70 * best_e) - eps`。
     - 分岐 (3) 非人間的な最善手（`best_hp < 10%`）の救済:
       - `best_e < 0.5`: `e >= best_e - ENIGMA9_MIN_DELTA_E - eps` かつ `find <= 0.50 + eps`。
       - `best_e >= 0.5`: `e >= max(ENIGMA_REPORT_SURPLUS_MIN_E if best_e >= ENIGMA_DEFICIT_BEST_TRAP_E else 0.5, 0.70 * best_e) - eps` かつ `find <= ENIGMA_REPORT_SEMI_FORCED_MAX_FIND + eps`。
     - 分岐 (4) 低罠度局面（`best_e < 0.5`）の小損スワップ: `e >= best_e - ENIGMA9_MIN_DELTA_E - eps` かつ `find <= 0.50 + eps`。
   - `semi_forced` 時の `min_semi_e` も `max(ENIGMA_REPORT_SEMI_FORCED_MIN_E, ENIGMA_REPORT_SEMI_FORCED_E_RATIO * best_e)` に改め、`min(best_e, 4.0)` の頭打ちを撤廃する。
2. **旧層 `_winning_natural` の罠破壊防止**:
   - `ai.py:4913` で `report_active=True` のときは `trap_e = math.inf` にせず、`best_entry["e"] >= ENIGMA9_NATURAL_TRAP_E` の手番では `enigma9_natural_pick` の通常罠保持ガード（または `c["e"] >= 0.70 * best_entry["e"]` かつ `c["find"] <= max(0.35, best_entry["find"] + 0.05)`）を課す。`report_active=False` のときは従来どおり `trap_e = math.inf`。

---

### 改修5：先読み（Ponder）呼び忘れ修正と wave2 注入候補ウォーミング（着手速度の改善）（Plan: Task 4）

**目的**: 監視対局での難解（赤）手番の着手決定時間を旧水準（中央値 ~0.3秒）以下へ引き戻す。判定結果には一切影響しない（キャッシュ温めのみ）。

1. **先読み漏れの解消（3箇所・すべて `_opening_fast()` ガード付き）**:
   - `opening_fast_moves`（19路 `depth < 12`）では `_opening_backfill_worker` がエンジン空きの `0.3s` 窓を必要とする（`2026-12-20-enigma-opening-fast-design.md` §3）ため、**すべて `if not self._opening_fast():` でガード**する:
     - `EnigmaDeficitMixin._opening_deficit_move`（`ai.py:5275` の `return` 直前）に `if not self._opening_fast(): self._start_ponder(pick["gtp"], probes.get(pick["gtp"]), player)` を追加。
     - `EnigmaDeficitMixin._deficit_swap`（`ai.py:5298` の `return` 直前）に `cache = getattr(self, "_turn_probe_cache", None) or {}` 経由で `if not self._opening_fast(): self._start_ponder(pick["gtp"], cache.get(pick["gtp"]), player)` を追加（`_opening_deficit_move` で `report_active` に関わらずキャッシュへ記録する。`getattr` / `setattr` 経由で直接呼び出しテストも安全）。
     - `Enigma9Strategy._opening_natural_move`（`ai.py:3704`）でも `if not self._opening_fast(): self._start_ponder(pick["gtp"], probes.get(pick["gtp"]), player)` を追加。
2. **`_ponder_worker` の `issue_wave2` における親 `humanSL`＋注入9段候補の同時ウォーミング（`report_active=True` 時のみ）**:
   - `self._report_lowering_active()` が `False` のときは現行コードパスを一切変更しない（`tests/test_ai_enigma9.py::TestPonderWorker` を完全保護）。
   - `True` のとき、**`PonderLanes` のレーン漏れ・`("own", gtp)` 飢餓を絶対に起こさないよう単発ラッチ付き**で以下を実行する:
     - `base_targets = self._ponder_wave2_targets(analysis, player)` を取得。`cancelled()` なら即 `done()` して `return`。
     - まず `child` 局面へ `8 visits` の `humanSL` クエリ（`include_policy=True, ownership=False, visits=ENIGMA9_HP_CHILD_VISITS, extra_settings={"humanSLProfile": ENIGMA9_HUMAN_PROFILE, "ignorePreRootHistory": False}`）を1本発行する。
     - `hp_done = [False]` ラッチを使い、`callback`（`partial_result=True` を無視）と `error_callback` のどちらかが最初に到達した1回だけ後続を発火する:
       - `cancelled()` なら `done()` して `return`。
       - `human_policy` が取得できたら `enigma_inject_human_candidates(base_targets, best_gtp, child_hp_of, game.board_size, top_k=4)` を `all_targets` に追加（欠損・エラー時は `all_targets = base_targets` にフォールバック）。
       - `all_targets` が空なら `done()` して `return`。
       - 各 `g2` に対して `clean (500v)` + `hp (8v)` クエリを発行し、残りカウンタ `0` または `called_done` 単発ラッチで確実に `done()` を1回だけ呼ぶ。

---

## 3. テスト計画

1. **既存テストの全通過確認**:
   - `pytest tests/test_ai_enigma_report_lowering.py tests/test_ai_enigma_plus.py tests/test_ai_enigma_opening_deficit.py tests/test_ai_enigma_opening_fast.py tests/test_ai_enigma_natural_floor.py tests/test_ai_enigma9.py tests/test_ai_enigma_underdog.py tests/test_ai_help_text.py -q`
   - パッケージ既定（`0 / 0.0 / 0.7`）での既存テストはすべて無変更で通ること。
   - **唯一更新が必要な既存テスト境界**: `tests/test_ai_enigma_report_lowering.py::TestReportLoweringSettings::test_13plus_uses_6_point_surplus_reserve`（159〜167行）は旧 `rate = 0.35` を前提に `lead = 18.0`（`8.0 * 0.35 = 2.8 < 4.0`）を置いているため、新 `rate = 0.65` では `lead = 13.0`（`best_big` `lead_after=13.0`, `trap_big` `loss=4.0, lead_after=9.0` → 19路 `reserve=10.0` で `9.0 < 10.0` のため `None`、13路 `reserve=6.0` で `surplus=7.0 -> cap=4.55 >= 4.0, lead_after=9.0 >= 6.0` のため `"TRAP"`）へ更新する。
2. **新規ユニットテスト（`tests/test_ai_enigma_report_lowering.py` に追加）**:
   - **擬装自然度スコア**: `report_active=False` では `own_rare` 従来どおり、`report_active=True` では同じ `E`・同じ `loss` なら `own_hp=25%` の自然な罠が `own_hp=1.2%` の不自然な罠に勝つこと、`E=0.35` の小技では `reply_rare` が減衰すること、`find >= 0.50` の受けやすい手に `ring_decision["trap"]` が立たないこと。
   - **`underdog` 優先と難解 `deficit`**: `report_active=True` で `underdog` 資格手がある手番では `opening_deficit` に奪われず `underdog` が選ばれること；`underdog` 窓が閉じている手番（`lead <= 0` 等）では遅延せず即 `_opening_deficit_move` が走ること；`enigma_deficit_pick(..., hard_mode=True)` が `find >= 0.50, E < 1.5` の甘い損手や `1.0 <= best_E < 2.0` を壊す手を弾き、受けにくい損手を選ぶこと；`hard_mode=False` と直接呼び出し（`_turn_probe_cache` 未初期化）が安全に動くこと。
   - **余剰リード連続消費**: `need_acc_drop=False` でも `surplus_cap` が2.5目に閉じず高効率罠（例 `loss=4.2, E=6.3 > best 5.2, find=0.0`）を選べること；13路ヨセ（`cap=1.5, lead=25`）で `(1.5, surplus_cap]` の候補が `surplus_picks` 経由で `verified_all` のみに検証・採用され、`scored` を汚染せず `lead_after >= SURPLUS_RESERVE (6.0)` を厳守すること；超圧勝時の動的 `surplus_cap` が `verified_cap` で切り捨てられないこと。
   - **罠破壊ゼロ保証**: `enigma_report_fallback_pick` および `report_active=True` 時の `_winning_natural` が、`best_E >= 0.5` のあらゆる入力で `E < 0.70 * best_E` の手を一切返さないこと（ランダム入力1,000件のプロパティテストを含む）、かつ `best_E < 0.5` の非罠救済では `best_E - 0.20`・`find <= 0.50` を守ること。
   - **先読み同期とレーン安全**: `_opening_deficit_move` / `_deficit_swap` / `_opening_natural_move` が `_opening_fast()=False` のときだけ `_start_ponder` を呼ぶこと；`issue_wave2` の `report_active=True` 分岐で `cancelled()`・`error_callback`・`humanPolicy` 欠損のいずれでも `done()` がちょうど1回だけ呼ばれ、`report_active=False` は従来と完全一致すること。

---

## 4. 実測・検証プロトコル（実装後に実施し、新 spec に記録）

1. **同一局面4腕比較（`report_lowering_stock.py` / `report_lowering_agg.py`）**:
   - `calibration-data/enigma-report-lowering/sgf19/`（9局885手番）と `sgf13/`（11局577手番）で `off` / 保存済み `7eeef06a` JSON / `new_on` を比較し、以下を確認する：
     - ① `best_E >= 1.0` で `E < 0.70 * best_E` となる手番数が `fallback`・`natural`・`deficit` で **0件** になること
     - ② `off-best` 中の `easy (find >= 0.50)` の割合が大幅に減少すること（特に `deficit` で19路 `39件`・13路 `40件` → 数件以下）
     - ③ `trap` 中の `own_hp < 5%` / `< 2%` の割合が減少し、平均 `own_hp` が上がること
     - ④ 13路の `lead >= 20` 帯およびヨセ帯の最善手一致率・正確度が `7eeef06a`（`57.3% / acc 72.0`）から明確に下がること
     - ⑤ 全体の `E/turn` が落ちない（同等以上である）こと
2. **展開と勝敗の確認（自己対局 A/B）**:
   - `python -m katrain_debug.selfplay`（13路・相手プール `opponent_pool_13.json`・同じ seed 24対、`7eeef06a` 設定 vs 新実装）を走らせ、手が変わった後の展開を含めても勝率・相手の損失/手・本物の `game_report` の一致率と正確度が改善または維持されていることを確認する。
3. **盤面監視フローの着手時間計測（`watch_flow.py`）**:
   - `calibration-data/enigma-floor-first/watch_flow.py`（19路・相手考慮3秒・先読みあり）で、`_start_ponder` 追加＋wave2 注入候補ウォーミングにより難解（赤）手番の着手決定時間が短縮されることを確認する。
4. **ドキュメント同期**:
   - `.claude/rules/ai-parameters.md`、`.claude/rules/ai-strategies.md`、`docs/manual/src/06f_ai_enigma.html`（→ `python tools/build_manual.py`）、必要に応じ `katrain/i18n/locales/{jp,en}/LC_MESSAGES/katrain.po`（→ `python tools/compile_mo.py`）を更新し、`docs/superpowers/specs/` に計測記録を残す。

---

## 5. 期待される改善効果のまとめ

| 難解＋の特徴軸 | 現行（`7eeef06a`）のボトルネック | 本設計でのルール変更による効果 |
|---|---|---|
| **① 相手を間違えさせる（罠の鋭さ）** | `winning_natural`・`deficit`・`fallback` の計60手番（19路41・13路19）で最善手の強罠（`E >= 1`）を7割未満へ潰していた。`underdog` が885手中1回に餓死 | 全出口で **`best_E >= 0.5` の `E >= 0.70 * best_E` を厳格化（罠破壊ゼロ）**。`underdog` を `deficit` より先判定にしてハイリスク罠を復活 |
| **② 受けやすい損手を打たない** | `deficit` が `own_hp >= 10%` で `find` を見ず、13路の31%・19路の18%で `find >= 0.50` の見え見えの甘手を打っていた | `loss * (1 - 0.70 * find) + 0.90 * E`＋甘手フィルタにより、**見え見えの損手（`find >= 0.70`）を100%排除**しつつ平均 `E` を1.5〜1.6倍に向上 |
| **③ 人間らしさ** | `net` 式の `own_rare` が低確率手ほど最大+1.0加点し、通常の罠の約半数が `own_hp < 5%` に偏っていた | 挑戦者の `own_rare` を **「擬装自然度ボーナス」へ反転**し、`E` を落とさず `<5%`・`<2%` のAI臭い外しを約半減 |
| **④ 一致率・正確度のさらなる低下** | `acc <= 50` 到達後に `surplus_cap` が2.5目に閉じ、13路ヨセでも `cap=1.5` 目で候補が捨てられ、リード20目超で一致率57.3%に逆転 | `need_acc_drop` を順位重み専用に分離し、ヨセ・大差の余剰プローブ帯を解放して **リード20目超・ヨセの一致率と正確度をさらに引き下げ** |
| **⑤ 盤面監視中の速さ** | `deficit` / `swap`（全手番の約25%）で `_start_ponder` 呼び忘れ＋注入候補が wave2 未温め | 全経路で `_start_ponder` 発火（`_opening_fast()` ガード付き）＋wave2 で親 `humanSL` と注入9段候補を先読み温め＋確定廃棄プローブ除去 |

---

## 7. Task 1 の実装記録（2026-12-21・Claude）

実装は改修3・改修4のとおり。次の 3 点だけ設計と違えた。

1. **(1b)「静かな余剰」の分岐は入れなかった。** 最善手が罠でない手番（best_E < 0.8）で、罠でない手に余剰リードを払う分岐。
   「鋭い罠」に限るという Task 1 の目的と食い違い、以前にユーザーが退けた「受けやすい損な手」に当たる。同じ局面の entries（13路と19路の計 774 手番）で
   選ぶ手を変えたのは 1 手番だけ（13路 d=106 の D10）。
2. **余剰帯の追加プローブは出口の在庫（verified_all）にだけ回す。** 設計は「over_route に入れない」だった。検証済みの損失が cap の内側に収まった手も
   通常の net 比較には入れない。これで選ぶ手が変わるのは出口が働く手番だけになる。
3. **勝勢の差し替えの歯止めは、出口と同じ式を前フィルタとして掛ける（`enigma_report_keep_trap`）。** 最善手を残し、`trap_e=inf` で
   `enigma9_natural_pick` を呼ぶ。レポート引き下げ OFF のときは掛けない（ビット同一）。

**設計の主張の検証**（実戦の同じ局面の比較データ `calibration-data/enigma-report-lowering/`）:

- 罠を壊す差し替え（19路 21 回・13路 11 回）は**確認した**。
  - 19路 21 回の内訳: 出口 6・勝勢の差し替え 15。
  - 13路 11 回の内訳: 出口 6・勝勢の差し替え 5。
  - これとは別に、序盤の劣勢でも 19路 16・13路 6 回あった。これは Task 3 の範囲。
- 13路のリード帯別の最善手一致率は**確認した**。
  - リード 10〜20: 25.0%
  - リード 20〜50: 57.3%
  - ヨセ: 50.4%
- ブレーキの説明は**一部だけ当たる**。
  - 13路でリード 20 以上の手番のうち、最善手を打った 63 手は次のとおり。最善手の 9段 hp が 0.9 以上で差し替えられない手番が 23、0.7〜0.9 が 16、ヨセが 27 だった。
  - 「正確度が目標に届いた後は 2.5 目に閉じる」ブレーキは主に 19路の問題だった。19路でリード 20 以上の手番のうち、正確度 50 以下は 245/475。
  - 19路の例（J19・リード 78）の原因はこのブレーキで、ヨセではない（その手番は yose=False・対局中の正確度 47.8）。
  - 13路の例（D12・損 7.8）は、新しい式でも余剰リードの罠の上限が約 5.1 目で、まだ届かない。

**オフライン検算**（Step 4・`extend-stock-{19,13}-20261220.json` の entries。cap は設定値からの近似・KataGo 不要）:

| 盤 | 正確度の目標 | 出口の手数 旧→新 | 罠を壊す手 旧→新 | E 平均 旧→新 | find 平均 旧→新 | 損 平均 旧→新 | 失った手／増えた手／替わった手 |
|---|---|---|---|---|---|---|---|
| 19路 | 未達 | 248→251 | 16→0 | 4.09→4.45 | 0.08→0.06 | 3.52→4.56 | 12／15／19 |
| 19路 | 到達後 | 173→251 | 14→0 | 3.21→4.38 | 0.09→0.06 | 0.71→3.42 | 7／85／26 |
| 13路 | 未達 | 105→96 | 15→0 | 2.54→2.96 | 0.18→0.10 | 1.45→1.74 | 14／5／2 |
| 13路 | 到達後 | 92→96 | 14→0 | 2.15→2.94 | 0.20→0.10 | 0.64→1.52 | 13／17／5 |

- 「罠を壊す手」の定義: 最善手の E >= 0.5 で E < 0.7 × 最善手、または最善手の E < 0.5 で E < 最善手 − 0.2 か find_hp > 0.5。最善手の E >= 1 に限ると 19路 10→0・13路 3→0 になる。
- 失った手はすべて罠を壊す手だった。
- cap の外で選ぶ手（余剰リードの罠）の残りリードの最小は、19路 64.9 目・13路 24.3 目で、確保ライン以上だった。
- cap の内側の分岐（橋渡し・救済・小損）は、従来どおり通常の上限だけで縛る。13路の小差では確保ライン未満も残る（旧版と同じ）。

**残る懸念**:

- 罠を壊さない条件は、一致率を**上げる**向きにも働く。いま最善手以外を打っている手番のうち、19路 23/885（約 +2.6pt）・13路 11/577（約 +1.9pt）が最善手に戻る見込み。
- 余剰帯の追加プローブは 1 手番に最大 4 本の子局面解析を足す。
- 実戦の一致率・勝敗・着手時間は未計測。測るなら `report_lowering_stock.py` で実戦の同じ局面を比べる。

**実戦の同じ局面での計測**（13路・実戦 11 局 577 手番・`report_lowering_stock.py` を新しいコードで走らせ直した結果）:

- データは `calibration-data/enigma-report-lowering/report-lowering-13-v2t1-20261221.json`、集計は `v2_task1_compare.py`。旧コードの結果（`report-lowering-13-20261221.json`）と同じ局面で並べた。
- 腕のうち off はコード上ビット同一なので、新 off − 旧 off を走らせ直しの揺れの物差しにする。

| 比較 | 最善手一致率（局平均の差・95% 区間） | 正確度 | 相手の期待損失 E/手 |
|---|---|---|---|
| 旧 on − 旧 off | −4.8pt [−6.3, −3.1] | −4.0 | +0.11 |
| 新 on − 新 off | **−3.4pt [−5.2, −1.5]** | −2.8 | +0.10 |
| 新 off − 旧 off（揺れ） | +2.0pt [−0.1, +4.2] | −0.2 | +0.02 |
| 新 on − 旧 on | +3.4pt [+1.2, +5.4] | +1.0 | +0.00 |

**読み方**:

- **13路では、Task 1 は一致率を下げる効果を約 1.4pt 弱めた。** 束の効果は −4.8pt から −3.4pt に縮んだ。
  - 新 on − 旧 on の +3.4pt には、揺れの +2.0pt が乗っている。揺れを差し引いた正味の差は約 +1.4pt。
  - これは、罠を壊さない条件で最善手に戻る見込み（約 +1.9pt）と同じ向き・同じ大きさ。
- 50 手以降は、旧 on −10.4pt → 新 on −6.2pt。
- リード帯別の新 on の一致率: 6〜10 は 43.2→50.6%、10〜20 は 25.4→31.4%、20〜50 は 56.6→57.8%、50 以上は 50.0→59.4%。
  - **設計のねらい（リード 20〜50 の 57% を下げる）は 13路では達成していない。**
- E/手は変わらない（on − off で +0.10 対 +0.11）。罠の鋭さは保った。
- 余剰帯の追加プローブは、実局面の 23 手番で発火した（うちヨセ 20）。出口の在庫に入った手は 31、そのうち実際に打った手は 7。配線は実局面でも働く。
- 差し替えの出口と自然な手への差し替え（on）は 52→47 手。最善手の罠を壊していた手は 21→10 で、最善手の E >= 1 に限ると 11→3。
  - 残りの出口 4 手は、戦略の中の測定では条件を満たしている（構造上そうなる）。測り直しのプローブで 0.7 倍を割って見えるだけ（探索の非決定性）。
  - 残りの自然な手 6 手は、最善手が罠でない（E < 0.5）手番の差し替え。Task 1 の対象外。
- 着手時間（on 腕）は、中央値 0.08 秒のまま、p95 は 0.19→0.23 秒。
  - ただし on 腕は off 腕の後に同じ局面を読むのでキャッシュが温まっている。実戦の時間ではない。
- 19路は未計測。19路の一致率を上げ止めていたブレーキ（正確度到達後の 2.5 目）は 19路に多いので、向きが違いうる。
- 手が変わった後の展開と勝敗も未計測。

**19路と、劣勢演出 ON の 13路の計測**:

測り方:
- 19路は実戦 9 局・885 手番。劣勢演出はローカル設定のまま ON（100 手まで・深さ 3・調べる手数 12）。
  - データ: `report-lowering-19{a,b}-v2t1-20261221.json`
  - 比較: `v2-task1-compare-19-20261221.txt`
- 13路は、ユーザーが劣勢演出を常に ON にする予定（13路は 50 手まで）なので、`underdog_until_move=50` を全腕に上書きして測り直した。深さ 2.0・調べる手数 6 はローカル設定のまま。
  - 旧コード（40f65eac の作業ツリー）と新コードを同時に走らせた。着手時間も同じ条件で比べられる。
  - データ: `report-lowering-13ud50-{old,v2t1}-20261221.json`
  - 比較: `v2-task1-compare-13ud50-20261221.txt`

| 盤・条件 | 新 on − 旧 on（一致率） | 揺れ（新 off − 旧 off） | 束の下げ幅 旧 → 新（on − off） | 正確度 新 on − 旧 on | E/手 新 on − 旧 on |
|---|---|---|---|---|---|
| 19路（劣勢演出 100 手） | +1.2pt [−0.4, +2.7] | +0.1pt | −6.9 → −5.8pt | **−3.5** [−7.2, −0.3] | +0.10 |
| 13路（劣勢演出なし） | +3.4pt [+1.2, +5.4] | +2.0pt | −4.8 → −3.4pt | +1.0 | +0.00 |
| 13路（劣勢演出 50 手） | +2.3pt [−0.0, +4.4] | −0.9pt | −4.1 → **−0.8pt** | +0.8 | +0.02 |

結果:
- **19路では、一致率はほぼ変わらない（+1.2pt・区間が 0 をまたぐ）。**
  - 正確度は −3.5 で、むしろ下がった。E は +0.10 で強くなった。
  - 出口の差し替えは 52→62 手、損の平均は 2.29→3.40 目、最大は 17.3 目。超大差での上限の引き上げが効いている。
  - 最善手の罠（E >= 1）を壊していた差し替えは 21→6。残りは測り直しのぶれ。例として 185814 d192 を再実行すると、差し替え先 F2 の E が 0.67→1.56、find が 0.50→0.02 と変わり、戦略は 0.7 倍の条件で F2 を落として最善手を打った。
- **13路では一致率が上がった（+1.4〜3.2pt）。劣勢演出 50 手と組むと、束の下げ幅はほぼ消える（−0.8pt [−2.9, +1.3]）。**
  - 上がった分の正体は、罠を壊していた差し替えが最善手に戻ったこと。出口＋自然な手は 53→41 手、壊していた手（最善手の E >= 1）は 11→2。
  - 出口で選ぶ手は鋭くなった（E 2.26→2.74・find 0.18→0.13・損 0.97→1.90 目）が、回数が減った。
  - 劣勢演出そのものは、11 局で 3〜4 回しか発火しない（深さ 2.0・調べる手数 6）。劣勢演出 ON の条件で差が開いたのは、主に揺れと 50 手までの手番の違い（新 on − 新 off が +1.8pt）による。
- 着手時間は、旧・新を同時に走らせた 13路で、中央値 0.16 秒・p95 0.56 秒とも同じ。キャッシュが温まった後の値。
- **結論**: Task 1 は「罠を壊さない」と「余剰リードを使い切る」の両立を目指したが、一致率を下げる目的とは 13路で逆向きに働く。19路は正確度と E が良くなり、一致率は横ばい。採否（13路で 0.7 倍の条件を緩めるか等）はユーザーの判断。

**13路だけの緩和（2026-12-21・Gemini 案・コミット `f63d461f`）**:

問題: 劣勢演出 50 手と組むと、Task 1 で束の下げ幅が −0.8pt まで縮んだ。原因は、最善手の E が 3.5〜8 と特大の手番で、0.7 倍の条件がそれ自体十分受けにくい手まで落としていたこと。

設定キーは増やさず、クラス属性 `TRAP_KEEP` で 13路だけ条件の組を替えた（`Enigma13PlusStrategy.TRAP_KEEP = ENIGMA_REPORT_TRAP_KEEP_13`）。19路は Task 1 の値のまま（`ENIGMA_REPORT_TRAP_KEEP`）。
- 出口の全分岐（橋渡し・救済・半強制帯・余剰）で、要求 E を 0.5 × min(best_E, 2.5)（<= 1.25）にした。余剰リードの罠と救済（best_E >= 2）の下限は 1.0。
- 受けやすい手は、最善手が罠の手番にも禁止する。条件は find_hp > max(0.5, 最善手の find_hp) の手へは替えないこと。Task 1 は罠でない手番だけ 0.5 で禁止していたので、最善手が find > 0.5 の手番は「最善手よりは受けにくい手」まで許すことになる。
- 勝勢の差し替え（`enigma_report_keep_trap`）で残す手:
  - E >= 0.5 × min(best_E, 2.5) かつ find_hp <= min(0.50, max(0.45, 最善手 + 0.05))
  - または E >= 0.30 かつ find_hp <= 0.25

オフライン（extend-stock の検証済み entries に出口を通す・`v2_keep13_offline_check.py` → `v2-keep13-offline-20261221.txt`）:
- 19路: Task 1 のコード（`72141dcb` を git から読む）と手ごとに一致した。出口 251 手、勝勢の差し替えの前段（`enigma_report_keep_trap`）の 472 局面とも同じ。
- 13路: 出口が 96→103 手、E 2.96→2.87・find 0.10→0.11。
  - 増えた 7 手のうち 2 手は find 0.51・0.52。最善手自身が find 0.59・0.67 の手番で、上の「最善手の find 超」の緩みによる。

実戦の同じ局面（13路・劣勢演出 50 手・11 局 577 手番）:
- データ: `report-lowering-13ud50-keep13-20261221.json`
- 比較: `v2-keep13-compare-13ud50-vs-{old,v2t1}-20261221.txt`
- この回は単独で走らせたので、着手時間は旧版・Task 1（2 本同時）とは比べられない。

| | 旧版 | Task 1 | 13路の緩和 |
|---|---|---|---|
| on の一致率 | 36.6% | 38.6% | **34.8%** |
| 束の下げ幅（on − off） | −4.1pt [−6.2, −1.9] | −0.8pt [−2.9, +1.3] | **−4.4pt [−6.7, −1.9]** |
| 同・50 手まで | −1.5pt | +1.8pt | −2.5pt [−4.7, −0.4] |
| 同・50 手から | −8.5pt | −6.3pt | −7.4pt |
| 正確度（on − off） | −2.4 | −2.3 | −3.3 [−6.0, −0.5] |
| E/手（on − off） | +0.06 | +0.11 | +0.10 |
| 出口＋自然な手の差し替え | 53 | 41 | 57 |
| うち受けやすい手（find > 0.5） | 15（最善手 E >= 0.5: 2） | 7（1） | **6（0）** |
| 差し替え先の find（<=0.25 / 0.25〜0.5 / >0.5） | 27 / 11 / 15 | 24 / 10 / 7 | 34 / 17 / 6 |
| 差し替え先の E・find 平均（最善手の E） | 1.39・0.35（1.69） | 1.92・0.26（1.58） | 1.90・0.24（2.23） |

- 主な指標は、同じ回の中の on − off（−4.4pt）。その回の揺れの物差し（off2 − off）は +0.7pt [−0.7, +2.2]。
- 別の回との比較は揺れが大きい。ビット同一の off どうしでも、旧版の回とは −1.6pt [−3.2, −0.1]（50 手から −3.1pt）ずれる。
  - 緩和 on − Task 1 on: 一致率 −4.3pt [−6.7, −2.0]（off どうし −0.7pt）。E/手 −0.02。
  - 緩和 on − 旧版 on: −2.0pt [−4.2, +0.3]（off どうし −1.6pt）＝旧版との差は示せない。
- 戻ったのは 50 手までの分。on − off は Task 1 の +1.8pt から −2.5pt になった。50 手からは −6.3 → −7.4pt で、揺れの範囲で変わらない。
- E は全体では保った（on − off +0.11 → +0.10）。ただし内訳がずれた。
  - 50 手から: +0.27 → +0.12（緩和 on − Task 1 on −0.15、off どうし +0.00）
  - 50 手まで: +0.01 → +0.06
  - リード 50 目以上の手番（4 局 31 手番）は、1 手の損が 0.74 → 1.12 目。
- 差し替え先の find の 0.25〜0.5 の帯は、Task 1 の 10 手から 17 手に増えた。受けやすい手（> 0.5）は増えていない。
- 「E < 0.7 × 最善手」の差し替え（最善手の E >= 1）は 2→12 手。条件を緩めたので、増えるのは設計どおり。
- 挙げた例の局面:
  - 新たに打つようになった手: 221351 d50 K11（E 1.41・find 0.01）、d56 A3、235424 d50 M5、160155 d112 D1、101100 d106 D10。
  - 最善手のままの局面: 235424 d108（F1 は find 0.35 で E が足りない）、101100 d108。
  - ハーネスの測り直しでは、E が 1.25 を下回って見える手（M5 1.03・D1 0.94）もある。
    - 235424 d50 を同じ設定でもう一度走らせると、戦略自身の読みで M5 は E 0.66・find 0.36 だった。条件に届かず、最善手 E2（E 4.41）を打った。
    - M5 は戦略の読みでも E が条件の境目にあり、選ばれるかどうかは読みのぶれ次第。
- **結論**: 13路は、束の下げ幅が旧版並みに戻った（主に 50 手までの分）。E は全体では保ったが、50 手からの E は下がった。受けやすい手へは替えていない。リード帯ごとの一致率（Task 1 → 緩和）は、10〜20 目 31.1→26.9%、20〜50 目 59.8→56.1%、50 目以上 58.1→41.9%（4 局 31 手番）。

---

## 8. Task 2 の実装記録（2026-12-21・Claude）

### 8.1 実装したこと

- 定数（`ai.py` の `ENIGMA_REPORT_*`）: `W_DECEPTIVE_NAT` 0.45 / `NAT_HP_REF` 0.20 / `REPLY_RARE_E_REF` 1.0 / `REPLY_RARE_MIN_SCALE` 0.25 / `FIND_GATE_START` 0.50 / `RING_EASY_FIND` 0.50。
- 純関数:
  - `enigma9_deceptive_natural_score`: 改修1 の式どおり。`net = E + reply_rare × min(1, max(0.25, E / 1.0)) + 0.45 × prox × 受けやすさの減衰 × min(1, own_hp / 0.20) − 損 × 重み`。
  - `enigma_report_reply_rare_scale`: reply_rare の減衰係数。
  - `enigma_report_nat_gate`: find_hp が 0.50 以下は 1、0.85 で 0（`ENIGMA9_OWN_RARE_FIND_FADE`）。
  - `enigma_report_ring_trap`: 罠の輪の判定。
- 着手生成: 束（`_report_lowering_active()`）が ON のときだけ、`Score` の net を新しい関数で計算する。
  - 最善手とヨセは w_nat = 0。reply_rare の減衰は最善手にも掛かる。
  - OFF は従来の `enigma9_net_score` のまま。OFF で新しい関数が呼ばれないことをテストで確かめた。
  - ログの `Score` 行は ON のとき `(w_own=0.0)` になり、末尾に ` w_nat=0.45`（最善手・ヨセは `0.00`）が付く。`parse_enigma.py` の正規表現はそのまま通る。
- 罠の輪: 基底クラスのメソッド `_ring_trap` を 5 か所に入れた（Report fallback / Near / Natural / Deviate / Deficit swap）。
  - ON: 「ΔE >= 0.5 かつ find_hp < 0.50」または「E >= 2.0 かつ find_hp <= 0.25」。
  - OFF: 従来の「ΔE >= 0.5」。
  - Underdog / Overdraft / Gamble（常に罠）・序盤の劣勢・最善手（常に無印）は変えていない。
- テスト: `tests/test_ai_enigma_report_lowering.py` の `TestDeceptiveNaturalScore`（式）と `TestDeceptiveNaturalWiring`（着手生成）。
  - 同じ E・損・find で、OFF は hp 1.2% の手、ON は hp 25% の手を打つ。
  - 受けやすい手（find 0.60）の外しは、OFF は罠の輪あり、ON は無し。
  - 難解系・盤面監視・自己対局のテスト 1786 件が通る。

### 8.2 根拠データの確かめ

- 「レポート引き下げ ON の通常の罠のうち own_hp < 5% が 19路 143/298・13路 80/156（< 2% は 58/156）」は、`report-lowering-{19-smoke,19a,19b,13}-20261221.json` の on 腕で一致した。
  - 19路の < 0.5% は 0（ローカルの自然さの床 1%）。13路は 25（床 0.1%）。
- 「自然な罠ほど相手を崩す」を支えるのは 19路のデータだけ。
  - `2026-12-17-enigma-natural-floor-design.md` §4.2 の 19路: hp < 0.5% の外しは gain −0.86 目、25% 以上は +1.23 目。
  - ただし実現値はどの帯でも E とほぼ同じ。gain の差は払った損（vloss 4.01 と 3.08）から来ている。
  - 同じ表の 13路は単調でない（2〜5% +2.04・5〜25% −0.02・25% 以上 +0.54）。
- 逆向きの実測もある。`2026-08-10-enigma9-strategy-design.md` 追記12 実測1（13路 154 手番）:
  - 相手の実損失の回帰で own_rare は +1.37（t=2.0）。珍しい手ほど、相手が 9段の想定より崩れている。
  - own_hp >= 0.25 の外しは E 2.14 に対し、実損失 0.43（n=16）。
  - reply_rare の t=−0.4 は、この同じ回帰の数字。
- まとめ: この変更の根拠は、相手が崩れるかではなく次の 2 点。
  - 人間らしさ。ユーザーが盤面監視で差し替えた外しは hp < 0.5% に集中していた（natural-floor §4.1）。
  - 同じ E なら hp の低い手ほど目数を払っていた。

### 8.3 オフライン検算（KataGo 不要）

`calibration-data/enigma-report-lowering/v2_task2_offline_check.py`。結果は `v2-task2-offline-20261221.txt`。

- 入力: `enigma-natural-floor/{e19,e13}.json`。実戦ログの `Score` 行で、レポート引き下げ・自然さの床より前の対局。
- 記録された net を旧式で再構成し、手番ごとに own_rare の重み（ヨセは 0）と損の重みを逆算した。
  - 再構成が合わない手番は 1 手番ずつだけ。
  - 記録の net での選び直しは、記録の手と 19路 341/347・13路 892/926 で一致した。
- 比べた腕:
  - Task 1: 現行の束 ON。最善手の own_rare 0、ΔE 床の絶対罠免除、自然さの床（ローカル値 19路 1%・13路 0.1%）。
  - Task 2: Task 1 に今回の変更を足したもの。
- 見たのは通常の外し（ΔE 床 → 局所性の帯 → net 比較）だけ。

| | 19路 Task 1 | 19路 Task 2 | 13路 Task 1 | 13路 Task 2 |
|---|---|---|---|---|
| 通常の外し | 192/347（55.3%） | 185（53.3%） | 550/926（59.4%） | 508（54.9%） |
| 外しの own_hp < 5% | 37.5% | **27.6%** | 56.9% | **38.2%** |
| 同 < 2% | 16.7% | 12.4% | 40.4% | 26.8% |
| 同 >= 25% | 19.3% | 33.0% | 15.5% | 29.1% |
| 外しの平均 own_hp | 0.155 | 0.225 | 0.122 | 0.198 |
| 外しの E・find・損 | 3.20・0.114・2.76 | 3.27・0.103・2.79 | 1.92・0.181・1.47 | 2.03・0.173・1.39 |
| 全手番の E・損 | 2.53・1.53 | 2.53・1.49 | 1.73・0.87 | 1.72・0.76 |
| E が最善手より小さい外し | 9 | 5 | 37 | 19 |
| 罠を壊す外し（最善手 E >= 0.5 で E < 0.7 倍） | 0 | 0 | 3 | 0 |
| 小技（E < 0.6・find <= 0.25） | 10 | 10 | 72 | 48 |
| 罠の輪（新しい判定） | 151 | 149 | 312 | 300 |
| ユーザーが差し替えた外しを打たなくなる | 5/6 | 6/6 | 13/24 | 19/24 |
| うちユーザーの手と同じ | 1 | 1 | 4 | 7 |

- 変わった手番: 19路 49（外し→最善手 16・最善手→外し 9・別の外し 24）、13路 186（63・21・102）。
- ΔE 床の安い経路（損 0.3 以下）で通った外しは 19路 17→14・13路 123→117。擬装自然度の加点で、安い手への外しは増えていない。
- 19路の「差し替えた 6 手を全部解消」のうち 5 手は、Task 1 の時点（自然さの床 1%）で既に解消していた。Task 2 で増えたのは 1 手。
- Gemini の数字（重み 0.4・外し率 57.9→56.1% など）は、基準が違うので再現できない。ここの基準は、床と ΔE 床の免除を掛けた現行。変化の向きは同じ。
- 局所性の σ: ログは σ 3 の対局（prox から推定）。いまのローカル設定（13路 1.0・19路 5.0）の prox に換算した版も同じファイルの後半に出した。
  - 13路: 外しの own_hp < 5% は 53.9→41.7%、外しの率は 54.5→51.5%。
  - 19路: 40.6→27.3%、56.8→53.9%。

### 8.4 気をつける点

- 通常の外しが減る（19路 −2.0pt・13路 −4.5pt の手番が最善手へ）。一致率を上げる向き。
  - 外しが減った手番では、出口（Report fallback）が別の手を打ちうる。
  - このデータには着手後のリード・勝率・9段候補の注入が無いので、出口が何を打つかは分からない。
  - 正味の一致率は、実戦の同じ局面の再計測（`report_lowering_stock.py`）で測った（8.5）。
- 罠の鋭さ（E）は全手番で横ばい。ただし相手が実際に崩れるかは確かめていない（8.2 の逆向きの実測）。
- 勝敗・展開は未計測。

### 8.5 実戦の同じ局面の再計測（2026-12-21）

`report_lowering_stock.py` を Task 2 のコード（`d0a3b541`）で走らせ、同じ局面の前回の回と並べた。

- 13路: 劣勢演出 50 手。相手は keep13 の回（`report-lowering-13ud50-keep13-20261221.json`）。
- 19路: ローカル設定のまま。相手は Task 1 の回（`report-lowering-19{a,b}-v2t1-20261221.json`）。
- データ: `report-lowering-13ud50-task2-20261221.json`・`report-lowering-19-task2-20261221.json`（19路 9 局を 1 ファイル）。
- 集計: `v2-task2-compare-13ud50-vs-keep13-20261221.txt`・`v2-task2-compare-19-vs-v2t1-20261221.txt`（`v2_task1_compare.py` と `v2_task2_compare.py`）。

| | 19路 前回 → Task 2 | 13路 前回 → Task 2 |
|---|---|---|
| on の一致率 | 30.6 → 32.8%（**+2.4pt [+0.7, +4.4]**・off どうし −0.2pt） | 34.8 → 36.9%（+2.0pt [−0.6, +4.8]・off どうし +1.2pt） |
| 束の下げ幅（同じ回の on − off） | −5.8 → −3.2pt [−7.1, +0.2] | −4.4 → −3.6pt [−6.0, −0.7] |
| 同・19路 110 手から／13路 50 手から | −17.5 → −13.1pt（on どうし +4.0pt [+1.2, +6.6]） | −7.4 → −7.4pt |
| 正確度（on − off） | −11.6 → −10.5 | −3.3 → −4.8 |
| E/手（on） | 2.59 → 2.58 | 1.90 → 1.90 |
| 通常の外し（Deviate・賭け罠）の数 | 300 → 275 | 155 → 142 |
| 通常の外しの own_hp < 5% | 48% → **35%**（off どうし 46 → 48%） | 52% → 53% |
| 同 >= 25%・平均 own_hp | 22 → 35%・0.181 → 0.238 | 25 → 30%・0.158 → 0.188 |
| 通常の外しの E・find | 3.40・0.114 → 3.45・0.089 | 3.10・0.149 → 3.20・0.115 |
| 受けやすい外し（find >= 0.5） | 12 → 7 | 12 → 6 |
| 罠を壊す外し（最善手 E >= 0.5 で E < 0.7 倍） | 4 → 2 | 0 → 1 |
| on の手が変わった手番（off どうし） | 226（226） | 128（135） |

- **19路**: 狙いどおり、外しが自然になった。
  - own_hp < 5% は 48→35%。E は保ち、正しい受けの見つけやすさ find は 0.114→0.089 とむしろ下がった。
  - 代わりに通常の外しが 25 手減り、一致率が +2.4pt 上がった。off どうしの揺れ（−0.2pt）を超えている。
  - 束の下げ幅は −5.8 → −3.2pt に縮んだ。レポート引き下げを入れたときの回（−6.9pt）と比べると、半分ほどになった（別の回どうしの比較）。
  - 人間らしさと一致率の下げの交換。どちらを取るかはユーザーが決めること。
- **13路**: 自然さも一致率も変わらない（どちらも揺れの内）。
  - hp < 5% のまま残った外し 40 手番を見ると、ほとんどが E で最善手を 1〜6 目上回る罠だった（例 E 7.5 対 2.4、E 7.9 対 1.2）。最大 0.45 の加点では入れ替わらない。
  - on の手が変わった手番は 128 で、off どうしの揺れ（135）と同じくらい。Task 2 による入れ替えはほとんど起きていない。
- **オフライン検算（8.3）との食い違い**:
  - オフラインは 13路で hp < 5% が 56.9→38.2%（いまの σ 1.0 に換算しても 53.9→41.7%）と出た。
  - 実戦の同じ局面で変わらないのは、この 11 局では低 hp の外しの E の上積みが大きく、加点で順位が決まる手番が少ないため。
  - オフラインの効果は対局の母集団に強く依存する。オフライン検算だけで採否を決めないこと。
- 勝敗・展開は未計測。

## 9. 19路の「罠を壊さない」条件の天井と Task 3 の実装記録（2026-12-21・Claude）

### 9.1 19路の TRAP_KEEP の天井（コミット `ab1f83fc`・Gemini 案）

- Task 2 の再計測の後に Gemini が判断した。
  - Task 2 はそのまま残す（revert・重み変更・19路限定の分岐はしない）。
  - 13路の低 hp の外しは、加点ではなくローカル設定の `min_own_hp` で必要なときに調整する。
  - 19路の一致率の戻り（+2.4pt）は、0.70 × 最善手の E（上限なし）が大差・勝勢の手番で受けにくい自然な罠まで落としていたためとした。
- `ENIGMA_REPORT_TRAP_KEEP_19` を追加し、`Enigma19PlusStrategy.TRAP_KEEP` に載せた。
  - 要求 E = 0.6 × min(best_E, 3.0)、半強制帯 0.65 倍、下限 1.0。
  - 受けやすい手の禁止は、最善手が罠の手番にも掛ける。
  - 勝勢の差し替えの find 上限は min(0.50, max(0.40, 最善手 + 0.05))。絶対救済は E >= 0.80 かつ find <= 0.20。
  - 関数の既定（trap_keep=None）は Task 1 のまま。
- extend-stock-19 の出口（need_acc_drop）での検算:
  - 251 → 262 手。
  - hp < 5% は 0 のまま。
  - find > 0.5 は 1 → 4。
  - 平均 find は 0.059 → 0.066、E は 4.45 → 4.33。
  - 0.7 倍未満は 0 → 11。Gemini の試算は 257 → 270 手・find > 0.5 の増加 0 で、同じ向き。

### 9.2 Task 3 で実装したこと

すべて束（`_report_lowering_active()`）が ON のときだけ。OFF はビット同一。

- **劣勢演出の罠を先に**: `_defer_opening_deficit_for_underdog(player)`（基底は False）。
  - 次の条件が全部そろう手番だけ True を返す:
    - 束 ON。
    - 序盤の劣勢の窓の中。
    - 9段委譲の窓の外。
    - ヨセ前（sticky フラグと `endgame_move` の両方）。
    - 持碁狙い（aim_jigo）でない。
    - リードが `-opening_deficit_stop` より上。
    - `enigma9_underdog_window` が開く。cap は `enigma9_spending_plan` から取る。
  - 設計書の 6 条件に「持碁狙いでない」を足した。持碁狙いは cap と target を変えて早く返ることがあり、後へ回すと序盤の劣勢が試されないため。
  - True の手番は、劣勢演出の罠の判定の後（賭け罠・Deviate より前）と、候補が空の早期出口で `_opening_deficit_move` を呼ぶ。
    - 罠の判定の後の呼び出しは、`if over_win is not None:` の外に置いた。判定の cap と本体の cap がずれて罠の窓が開かなかった手番でも、序盤の劣勢が試される。
  - ログ `Deficit: deferred to the underdog trap (move N)` を足した。既存の接頭辞は変えていない。
- **キャッシュ**: 本体が取った親 humanSL を `_turn_parent_hp` に残す（同条件のクエリ）。
  - `_opening_deficit_move` は ON のとき、`getattr` でそれと `_turn_probe_cache` を使う。読むのはキャッシュに無い子局面だけ。
  - 直接呼び出し（`TestHook`）でも `setattr` で作る。
- **確定廃棄プローブの削減**: ON かつ最善手の hp >= 0.50 の手番は、hp 0.15 未満の手を読まない。
  - 上位 10 手のうち 0.15 以上の手は同じなので、選ぶ手は同じ。
  - ただし、その手は出口（Report fallback）の在庫 `_deficit_entries` からも消える。
- **`enigma_deficit_pick(hard_mode=True)`**:
  - 最善手の E >= 2.0 は従来どおり見送る。
  - 最善手の E が [1.0, 2.0) なら、E >= 0.70 × 最善手 かつ find <= max(0.35, 最善手 + 0.05) の手だけ残す。
  - find >= 0.50 の手は、E >= 1.5 のときだけ残す。
    - 設計書の `not (loss >= 1.5 and find >= 0.50 and E < 1.5)` は、この条件に含まれる。
  - 順位は 損 × (1 − 0.70 × min(1, find)) + 0.90 × E の最大。
  - 設計書の第2優先プール mild_ok（損 <= 2.5 かつ find < 0.50）は持たない。
    - mild_ok は上の find の条件を通る手の部分集合なので、上で何も残らない手番では必ず空になる。
    - 試作で確かめても 0 回だった。
    - そのため、プランの Step 1 の「hard_ok が空で mild_ok が選ばれる」テストは成り立たない。代わりに「何も残らなければ (None, guarded)」を確かめた。
- テスト: `tests/test_ai_enigma_report_lowering.py`（`TestDeficitHardMode` / `TestDeferOpeningDeficit` / `TestOpeningDeficitReportActive` / `TestDeferredDeficitEndToEnd`・計 26 件）。
  - 難解系・盤面監視・自己対局のテスト 1826 件が通る。`test_ai_enigma_opening_deficit.py` は無修正で通る。
- 先読み（`_start_ponder`）は Task 4 の範囲なので触っていない。

### 9.3 オフライン検算（KataGo 不要）

`calibration-data/enigma-report-lowering/v2_task3_offline_check.py`。結果は `v2-task3-offline-20261221.txt`。

- 入力は `enigma-opening-deficit/deficit-swap-stock-{real,13-real}-20261220.json`（窓の AI の手番・検証済みの候補つき）。
- 本体の `enigma_deficit_pick` を hard_mode=False / True で呼んで比べた。

| | 19路 従来 | 19路 Task 3 | 13路 従来 | 13路 Task 3 |
|---|---|---|---|---|
| 打つ手番 | 60 | 49 | 144 | 107 |
| 損 | 2.83 | 2.83 | 1.88 | 1.91 |
| E | 1.60 | **1.97** | 1.14 | **1.44** |
| find | 0.288 | **0.151** | 0.363 | **0.173** |
| find >= 0.7 | 9 | **0** | 26 | **0** |
| find >= 0.5 | 12 | 2 | 44 | 1 |
| 罠を壊す手（最善手 E >= 1 で E < 0.7 倍） | 5 | **0** | 8 | **0** |
| E < 0.5 | 13 | 3 | 46 | 16 |

- 合格基準（find >= 0.70 が 0・罠破壊 0・平均 E の上昇）は満たした。
- 設計書の試算（19路 打つ手番 60 → 59・E 2.56、13路 E 1.68）とは数が違う。設計書の式どおりに組むとこの表になる。
- 打たなくなった手番は 19路 11・13路 37（打つ手番の 18% と 26%）。
  - この手番は罠の探索（劣勢演出の罠・通常の外し・出口）へ回る。
  - 劣勢を作る回数は減りうる。実戦の同じ局面の再計測で、劣勢演出の罠と出口の数と合わせて見る。
- 劣勢演出の罠を先にした効果は、このデータでは測れない（局面ごとに 1 回だけ走らせた記録で、罠の候補を持たない）。

### 9.4 再計測で見ること

- 19路は TRAP_KEEP_19 と Task 3 が同時に入る。経路ごとに分けて読む。
  - fallback と natural は TRAP_KEEP。
  - deficit と underdog は Task 3。
- 劣勢演出の罠の発動（Task 2 の回は 19路 885 手番で 1 回）。
- deficit の find >= 0.5（Task 2 の回は 19路 39/218・13路 40/129）。
- on の一致率・E/手を Task 2 の回と並べる。
- fallback の数（hp 0.05〜0.15 の在庫が減った影響）。

### 9.5 実戦の同じ局面の再計測（2026-12-21）

- 方法:
  - `report_lowering_stock.py` を、Task 2 の回と同じ対局・同じ色で走らせた。
    - 13路は 11 局 577 手番で、`--set enigma13plus_underdog_until_move=50`。
    - 19路は 9 局 885 手番。
  - 比較は `v2_task1_compare.py` と `v2_task2_compare.py` で取った。
  - 記録:
    - `report-lowering-{13ud50,19}-task3-20261221.json`
    - `v2-task3-compare-{13ud50,19}-vs-task2-20261221.txt`
- 読み方:
  - 13路の TRAP_KEEP は変えていないので、on の差は Task 3 と揺れの分。19路は TRAP_KEEP_19 と Task 3 が同時に入っているので、経路ごとに分けて読む。
  - 物差しは 2 つある。
    - **on 同士の差**（新 − 旧）。
    - **同じ回の中の束の効果**（on − off）。Task 1・2 の記録で使った物差しで、TRAP_KEEP_13 の緩和もこれで決めた。
  - off 同士の差（コードは同じ）は揺れの大きさを表す。CI はブートストラップの幅で、run 間の揺れより狭く出る。

**一致率**

| | 13路 on 同士 | 13路 束の効果（on − off） | 19路 on 同士 | 19路 束の効果（on − off） |
|---|---|---|---|---|
| 全体 | 36.9 → 37.8%（+0.7pt [−2.2, +3.1]） | **−3.6 [−6.0, −0.7] → −1.4 [−3.6, +0.3]** | 32.8 → 32.4%（−0.1pt [−2.1, +2.4]） | −3.2 [−7.1, +0.2] → −3.6 [−6.9, −0.4] |
| off 同士（揺れ） | −1.5pt [−2.8, −0.1] | | +0.3pt [−1.7, +2.3] | |
| 序盤の劣勢の窓（13路 < 50・19路 < 110） | +2.9pt [−0.7, +5.8] | −1.1 → **+2.2** [−0.7, +4.7] | +2.9pt [+0.7, +5.1] | +1.8 → **+3.5** [+1.2, +5.5] |
| 　窓の off 同士 | −0.4pt | | +1.3pt [+0.2, +2.3] | |
| 窓の後 | −0.7pt [−3.7, +2.3] | −7.4 → −6.0 | −5.6pt [−7.7, −2.9] | −13.1 → −15.6 |
| 　窓の後の off 同士 | −2.1pt | | −3.0pt [−8.3, +2.2] | |
| E/手（on） | 1.90 → 1.95 | | 2.58 → 2.62 | |
| 正確度（on） | 63.2 → 63.9 | −4.8 → −0.9 | 44.1 → 44.3 | −10.5 → −9.7 |

**経路ごとの手（on・Task 2 の回 → Task 3）**

各手の値は、ハーネスが同じ局面で測り直したもの（戦略が打つときに見た値ではない）。

| | 13路 | 19路 |
|---|---|---|
| 劣勢演出の罠（Underdog） | 4 → **15** 回・E 2.22・find 0.09・15 手すべて hp < 10% | 1 → **7** 回・E 2.65・find 0.09・5 手が hp < 10% |
| 序盤の劣勢（Deficit） | 132 → 91 回 | 211 → 170 回 |
| 　E／find | 1.00 → **1.29**／0.399 → **0.203** | 2.03 → **2.48**／0.243 → **0.117** |
| 　find >= 0.5／>= 0.7 | 49 → **3**／28 → **0** | 41 → **3**／29 → **1** |
| 　罠を壊す手（最善手 E >= 1 で E < 0.7 倍） | 7 → **0** | 8 → 2 |
| 出口（Report fallback） | 39 → 39 | 66 → **92**（110 手以降 55 → 71） |
| 　E／find | ― | 4.28 → 3.82／0.067 → 0.081 |
| 　最善手 E >= 1 で E < 0.7 倍／TRAP_KEEP_19 の基準を下回る | ― | 3 → 19／1 → 1 |
| 　find >= 0.5 | ― | 0 → 3（オフライン検算は 1 → 4） |
| 勝勢の差し替え（Natural） | 15 → 15 | 14 → 21 |
| 通常の外し（trap） | 142 → 158 | 275 → 283 |

19路の序盤の劣勢に残った find >= 0.7 の 1 手と、罠を壊す 2 手は、ハーネスが測り直した値で見た数。`hard_mode` は戦略自身のプローブでは両方を 0 にする。差が測り直しの揺れによるものかは確かめていない。

**手が変わった手番の内訳**

- 序盤の劣勢の窓の中で、序盤の劣勢をやめて最善手を打った手番: 13路 15・19路 16。
  - オフラインで「打たなくなる」と出た手番（受けやすい損手しか無い手番）が、最善手に戻った。
  - 劣勢演出の罠へ移ったのは 13路 9・19路 5、通常の外しへ移ったのは 13路 8・19路 13。
- 19路の 110 手以降（Task 3 は働かない）:
  - 最善手 → 出口の差し替え: 11
  - 出口 → 最善手: 3
  - 最善手 → 勝勢の差し替え: 2
  - TRAP_KEEP_19 に帰せるのは、失った最善手 17 のうち約 10 手＝約 −2.5pt。束の効果の差（−13.1 → −15.6）とも合う。
  - 残りは通常の外しの出入り（最善手 → 罠 10・罠 → 最善手 7）。同じ区間で off 同士が −3.0pt 動いているので、揺れの分と読む。
  - on 同士の −5.6pt をそのまま TRAP_KEEP_19 の効果と読むのは過大。
- 1 手の判断時間（ハーネスの中央値／p95）は、劣勢演出の罠を読んだ後に序盤の劣勢を読む手番が増えたので少し伸びた。
  - 13路の窓の中: 0.07 / 0.30 → 0.11 / 0.38 秒
  - 19路の窓の中: 0.06 / 0.16 → 0.06 / 0.28 秒

**劣勢演出の罠の自然さ**

- 自然さの床（`min_own_hp`）は、束 ON のときに候補の前段（Prefilter）で掛かる。劣勢演出の罠の候補もこの床を通っている。
  - ローカル設定の床は 13路 0.001・19路 0.01。
  - 19路は 7 手すべて hp >= 1.3%。
  - 13路は 15 手のうち 7 手が hp 0.1〜0.4%。床の 0.1% ぎりぎりを選んでいる。
- 劣勢演出の罠の選択（`enigma9_underdog_pick`）そのものには、自然さの加点が無い。Task 2 の擬装自然度は、挑戦者のスコアにだけ掛かる。
- 直し方は 2 つある。
  - ローカルの `enigma13plus_min_own_hp` を上げる。ユーザー承認済みの手段だが、劣勢演出の罠以外の外しにも掛かる。
  - 劣勢演出の罠だけに床か加点を入れる。設計の判断が要る。

**結論**

- Task 3 の目的は満たした。
  - 序盤の劣勢から、受けやすい甘い損手と罠を壊す手がほぼ消えた。
  - E は 13路 +0.29、19路 +0.45。
  - 劣勢演出の罠が実際に打たれるようになった（13路 4 → 15、19路 1 → 7）。
- 一致率の下げは弱まった。
  - 甘い損手しか無い手番は最善手に戻るので、序盤の窓の on は両盤で約 +3pt。ただし 13路の CI は 0 を含み、19路は同じ区間の off も +1.3pt 動いた。
  - 束の効果（on − off）で見ると、19路の窓の中は on が off より一致する（+3.5pt）。
  - 13路の束の効果は全体で −3.6 → −1.4pt（CI が 0 をまたぐ）。うち約 1.5pt は off 側の揺れ。
  - 19路の全体は、110 手以降の TRAP_KEEP_19（約 −2.5pt）と打ち消し合った。
- 劣勢の回数・勝敗への影響は、同じ局面の比較では測れない。確かめるには自己対局か実戦が要る。
  - 序盤の劣勢を打つ回数は 19〜31% 減った。
  - 劣勢演出の罠は、応じられれば劣勢に入る。
- 13路の off 同士の揺れ（−1.5pt）が本物の揺れかは、13路をもう 1 回走らせると決着する（約 20 分）。

**訂正（2026-12-21・Gemini の指摘）: 束の効果は 2 本目の off 腕で読む**

- 同じファイルに 2 本目の OFF 腕 `off2` がある。上の表の「束の効果（on − off）」は 1 本目の off だけで読んでいた。
- 1 本目の off は、13路の今回の回だけ 40.7 → 39.3% と揺れた。off2 は 40.9 → 40.6% で、ほぼ動いていない。
- off2 と比べると、次のとおり。

| on − off2 | 13路 Task 2 の回 → 今回 | 19路 Task 2 の回 → 今回 |
|---|---|---|
| 全体 | −4.0 → **−2.8** | −4.3 → **−5.4** |
| 序盤の劣勢の窓 | −0.4 → +2.2 | +1.6 → +2.4 |
| 窓の後 | −7.3 → −7.3 | −11.6 → −15.2 |

- 13路の縮みは −3.6 → −1.4 ではなく、−4.0 → −2.8。窓の中で最善手が戻った分だけ。
- 19路は、窓の中の戻りより 110 手以降の天井の下げのほうが大きい。

### 9.6 劣勢演出の罠の自然さ（2026-12-21・Gemini 案）

- Gemini の判断:
  - 序盤の窓で最善手に戻った手番は、このままにする。
    - 約 9 割は、別の候補も find 0.60〜1.00・E ≈ 0 の甘い損手しか無い手番。残りは最善手の罠を守った手番。
  - 13路の再計測（もう 1 回）は不要（off2 で確認済み）。
  - ローカルの `enigma13plus_min_own_hp` は上げない。上げると、通常の外し 158 手のうち hp < 1% の約 39 手に波及する。
  - 代わりに、劣勢演出の罠だけに床と加点を入れる。
- 実装は、束 ON かつ劣勢演出の罠の窓が開いた手番だけ。設定キーは増やさない。OFF はビット同一。
  - `ENIGMA_REPORT_UNDERDOG_MIN_HP = 0.01`。
    - 追加プローブ（`enigma9_underdog_probe_picks(..., hp_of, min_hp)`）と、選択（`enigma9_underdog_pick(..., min_own_hp)`）の両方に課す。
    - Gemini の文面は `enigma9_overdraft_probe_picks` だった。しかし劣勢演出の罠の窓で実際に呼ばれるのは `enigma9_underdog_probe_picks` なので、そちらに入れた。
  - 順位は `u + 0.45 × min(1, own_hp / 0.20)`。Task 2 の擬装自然度と同じ尺度（`ENIGMA_REPORT_W_DECEPTIVE_NAT` / `ENIGMA_REPORT_NAT_HP_REF`）。
    - 返す dict の u は従来どおり。加点は順位にだけ使う。
  - 資格の無い手番は、後へ回した序盤の劣勢（hard_mode）が受ける。
  - `Underdog: played` の行の末尾に own_hp を出す（接頭辞は同じ）。
    - この行は捨て身の罠（`Overdraft: played`）と共用なので、束 OFF の捨て身の罠の行にも own_hp が付く。
    - calibration-data の解析スクリプトは、接頭辞と直後の手しか読まない（`turn_breakdown.py`・`underdog_by_lead.py`・`window_log_inventory.py`・`log_turns.py`・`report_lowering_stock.py` を確認）。
- 例（13ud50 の Task 3 の回）:
  - `202253`@49: K7（hp 0.4%）が選ばれた。同じ局面の M6（hp 6.8%・E 2.73・find 0.21）は、応じられた後のリードが +2.08 で帯の外。
    - 床があれば、この手番では劣勢演出の罠を打たない。
  - `235424`@34: D9（hp 0.2%）が選ばれた。B5（hp 2.1%・E 1.97）が、ほぼ同じ罠。
    - 床で B5 に替わる。
- テスト: `tests/test_ai_enigma_report_lowering.py` の `TestUnderdogNaturalness` / `TestUnderdogNaturalnessEndToEnd`（9 件）。
  - 確かめたこと: 床の境界、自然な双子への差し替え、加点は近い罠だけを覆す、既定のビット同一（乱数 300 回）、プローブの床、束 OFF は従来どおり。
- 計測は Task 4・5 の後にまとめて行う（Gemini の指示）。

## 10. Task 4 の実装記録（2026-12-21・Claude）

判定は変えない。キャッシュの温めだけ。

### 10.1 先読みの呼び忘れ（3 か所）

- `_start_ponder(pick, その手の子局面, player)` を、着手を返す直前に足した。
  - 3 か所とも `if not self._opening_fast():` で囲む。序盤を速く打つ窓では、補充（`_opening_backfill_worker`）が使うエンジンの 0.3 秒の空きを潰さない（`2026-12-20-enigma-opening-fast-design.md` §3）。
  - 束の ON/OFF は問わない。
- 3 か所:
  - `EnigmaDeficitMixin._opening_deficit_move`（`Deficit: played`）。
  - `EnigmaDeficitMixin._deficit_swap`（`Deficit swap: played`）。
    - 子局面は `getattr(self, "_turn_probe_cache", None) or {}` から取る。直接呼び出しでキャッシュが無ければ probe は None で、先読みは何もしない。
  - `Enigma9Strategy._opening_natural_move`（序盤の 9段委譲の `Natural: played … (opening`）。
- 序盤の劣勢は、束 OFF でも読んだ子局面を `_turn_probe_cache` に残す（getattr / setattr）。
  - 束 OFF の選択はこのキャッシュを読まない（読むのは束 ON の分岐だけ）。だから選ぶ手は変わらない。
- ほかの経路の先読み:
  - 劣勢演出の罠・賭け罠・Near・勝勢の差し替え・出口・外し・最善手は、もともと先読みしている。
  - 終局帯の入れ替え（`Terminal swap:`）は子局面プローブが無いので、先読みできない（範囲外）。
- 依頼文の「先読みしない手番 19路 235/885・13路 142/577」は、`report-lowering-{19,13}-20261221.txt` に行としては無かった。
  - 元の回の on 腕で数え直した（`report-lowering-19a/19b-20261221.json` 計 835 手番・`report-lowering-13-20261221.json` 577 手番）。
    - 序盤の劣勢＋差し替え: 19路 209（25.0%）、13路 130（22.5%）。
    - natural（序盤の自然な手と、先読みする勝勢の差し替えの両方を含む）を足すと: 236（28.3%）、148（25.6%）。
  - 依頼文の数字と同じ大きさ。

### 10.2 wave2 の親 humanSL と注入 9段候補（束 ON のときだけ）

- `report_warm = self._report_lowering_active()` が False なら、`issue_wave2` は従来のコードをそのまま通る。`tests/test_ai_enigma9.py::TestPonderWorker` は無変更で通る。
- True のときは `issue_wave2_report` を通る。
  1. 対象の基本は `_ponder_wave2_targets`。取り消されていれば、すぐ `done()`。
  2. 応手後局面に、親 humanSL を 1 本撃つ。条件は `_probe_children(parent_hp=True)` と同じ（`include_policy=True`・`ownership=False`・8v・`humanSLProfile`・`ignorePreRootHistory=False`）。
     - ownership を明示で False にするのは、ownerMap の有無が NN キャッシュのキーになるため。
  3. 返ったら（`partial_result` は無視）、humanPolicy で `enigma_inject_human_candidates(対象, 応手後局面の最善手, …, top_k=4)` を足す。
     - エラー・None・{}・humanPolicy 欠損なら、基本の対象だけ。
     - 対象が空なら `done()`。
  4. 各手に clean（500v）＋ hp（8v）を撃ち、全部返ったら `done()`。
- ラッチは 2 つ。
  - `hp_done`: 親 humanSL の callback と error_callback の、最初の 1 回だけを通す。
  - `finished`: `done()` を最初の 1 回だけにする。
  - どの経路でも、`done()` はちょうど 1 回。PonderLanes のレーンが漏れて、後ろの `own` ジョブが飢えることはない。
- 本番との違い:
  - 本番の注入は、shortlist・劣勢演出の罠・余剰の罠のプローブ・最善手を除いた上位 4 手（余剰が大きい手番は 6 手）。
  - 先読みでは、wave2 の対象と最善手を除いた上位 4 手で近似した。
  - 外れても、遊んでいた GPU の時間を使うだけ。

### 10.3 テスト

`tests/test_ai_enigma_report_lowering.py` の `TestPonderCalls`・`TestPonderWave2Report`・`TestPonderWave2ReportRealLanes` に 19 件。旧コードでは前の 2 クラスの 17 件のうち 10 件が落ちる。

- `TestPonderWave2ReportRealLanes`: 本物の PonderLanes で、親 humanSL を挟んでも後ろの own ジョブ（監視モードの本譜ノードのフル解析）が最後に出る。親 humanSL は wave2 の 2 手（`ENIGMA9_PONDER_WAVE2`）だけに出る。

- `TestPonderCalls`:
  - 3 か所が、打つ手の子局面を渡して先読みする。
  - 序盤を速く打つ窓では呼ばない。
  - 差し替えの直接呼び出しは、キャッシュが無くても安全。
- `TestPonderWave2Report`（`PonderLanes` をジョブごとに done を数える記録係に差し替えて確かめた）:
  - 親 humanSL が実際のクエリと同じ条件で先に出る。
  - 注入の 4 手が wave2 に加わり、done は 1 回。
  - 途中結果は無視する。
  - エラー・None・{}・humanPolicy 欠損では基本の対象だけ。
  - 親 humanSL を待っている間の取り消しでも、wave2 の前の取り消しでも、done は 1 回。
  - 対象が空でも done は 1 回。
  - 束 OFF は従来どおり。
- 関連テスト 1855 件が通る。

### 10.4 計測

着手時間は Task 5 で計測した（§11.4）。`calibration-data/enigma-floor-first/watch_flow.py`（19路・相手の考慮 3 秒・先読みあり）で、難解（赤）手番の着手決定時間を比べる。

---

## 11. Task 5: 計測と第2世代のまとめ（2026-12-21・Claude）

Gemini の Task 5 の指示（2026-12-21）で、次の 3 つを測った。KaTrain 本体を閉じたまま、GPU の仕事は 1 本ずつ流した。

- 実戦の同じ局面の比較（13路だけ。19路は流し直さない）
- 盤面監視フローの着手時間（Task 4 の前後）
- 13路の自己対局 A/B（第2世代の前と最終版）

計測の記録はすべて `calibration-data/enigma-report-lowering/` にある。

### 11.1 第2世代（Task 1〜4）でやったこと

どの変更も**終局レポート引き下げ（束）が ON のときだけ**働く。既定（束 OFF）の手はビット単位で変わらない。GUI の設定キーは増やしていない。

| Task | コミット | 中身 |
|---|---|---|
| 1 | `72141dcb`<br>13路の緩和 `f63d461f`<br>19路の天井 `ab1f83fc` | **罠を壊さない。** 差し替えの出口と勝勢の差し替えでは、最善手の罠を壊す手を打たない。条件は盤ごとのクラス属性 `TRAP_KEEP` に置いた。<br>・13路: E >= 0.5 × min(最善手の E, 2.5)<br>・19路: E >= 0.6 × min(最善手の E, 3.0)<br>どちらも受けやすい手（find > 0.5）は禁止。<br>**余剰リードの罠の解放。** 1 手の上限を広げ、正確度が目標に届いた後も絞らない。cap の外の帯も追加で読む |
| 2 | `d0a3b541` | 挑戦者の加点を、9段が打たない手ほど（own_rare）から、9段が自然に打つ手ほど（擬装自然度 0.45・受けやすい手は除く）へ替えた。E < 1 の小技の reply_rare を減らした。罠の輪を受けやすい手に付けない |
| 3 | `825c3ff6`<br>床 `e4bbb77e` | 劣勢演出の罠の窓が開いている手番は、序盤の劣勢より先に劣勢演出の罠を探す。<br>序盤の劣勢は、受けやすい損な手と、最善手の中くらいの罠を潰す手を打たない。損を find で割り引き、E を足した順位で選ぶ。<br>劣勢演出の罠には hp 1% の床と自然さの加点を入れた |
| 4 | `9c51bf89`<br>`f9ec02b7` | 次の 3 経路でも先読みを出す（序盤を速く打つ窓は除く）。<br>・序盤の劣勢<br>・最善手の差し替え<br>・序盤の自然な手<br>先読みの wave2 は、次の手番の親 humanSL と注入 9段候補も温める。判定は変えない |

### 11.2 実戦の同じ局面（13路・劣勢演出 50 手・最終版 `f9ec02b7`）

`report_lowering_stock.py --size 13 --set enigma13plus_underdog_until_move=50` を 1 回流した（11 局 577 手番）。比べた相手は 2 つ。

- 第2世代の前（`40f65eac`）: `report-lowering-13ud50-old-20261221.json`
- Task 3: `report-lowering-13ud50-task3-20261221.json`

集計は `v2_final_stats.py`（`v2-final-stats-13ud50-20261221.txt`）と `v2_task1_compare.py` / `v2_task2_compare.py`（`v2-final-compare-13ud50-vs-{task3,old}-20261221.txt`）。表の値は on 腕。

| 項目 | 第2世代の前 | Task 3 | 最終版 |
|---|---|---|---|
| 一致率（on / off2） | 36.6 / 41.8% | 37.8 / 40.6% | 38.8 / 40.0% |
| 束の効果 on − off2（局ごと平均 [95%]） | −5.0 [−7.1, −2.8] | −2.6 [−5.1, −0.5] | **−1.3 [−4.2, +1.8]** |
| 束の効果 on − off2（全手番をまとめた差） | −5.2 | −2.8 | −1.2 |
| 　50 手まで ／ 50 手から | −2.9 ／ −8.6 | +2.2 ／ −8.3 | +3.6 ／ −7.3 |
| 正確度（on） | 64.1 | 63.9 | 65.3 |
| E/手番（on / off2） | 1.90 / 1.86 | 1.95 / 1.85 | 1.94 / 1.83 |
| 劣勢演出の罠（回・hp < 1%） | 4・2 | 15・7 | **9・0**（hp 1.3〜8.0%） |
| 序盤の劣勢（回・find >= 0.5・E） | 117・38・1.06 | 91・3・1.29 | 91・3・1.42 |
| 罠を壊す手（TRAP_KEEP_13）<br>序盤の劣勢／差し替え／勝勢の差し替え | 9 / 0 / 4 | 1 / 2 / 2 | 1 / 1 / 1 |
| 通常の罠（hp < 5% / 平均 hp） | 67/153・0.175 | 76/158・0.165 | 71/157・0.191 |

- **劣勢演出の罠の hp 1% の床は効いた。** hp < 1% の手は 7 → 0 になった。打つ回数は 15 → 9 に減った。床の下の手は、序盤の劣勢（3）・通常の罠（2）・差し替え（1）へ回った。
- 束の効果は 2 通りで書いている。§9.5 の −4.0 → −2.8pt は、全手番をまとめた差（pooled）。この節の「局ごと平均」は、局ごとの差を平均した値。同じ Task 3 の記録で −2.8 と −2.6 になるのはこの違い。
- **一致率は Task 3 から +1.0pt（on 同士）。** 束の効果は −2.6 → −1.3pt に縮み、0 をまたいだ。
  - 50 手までは on のほうが off2 より一致率が高い（+3.6pt）。序盤の劣勢を打つ手番が減ったぶん、最善手が戻る。
  - 下げは 50 手からだけ（−7.3pt）。
  - on 同士の差（+0.9pt [−1.0, +3.6]）は揺れの内。
- **E/手番は保った**（off2 より +0.10）。
- 序盤の劣勢の find >= 0.7 は 0 → 2 になった。ただしこの find は計測側が後から測った値で、戦略が判断に使う find_hp とは別のクエリから出る。

### 11.3 19路（流し直さず Task 3 の記録を最終とする）

19路は流し直さず、`report-lowering-19-task3-20261221.json` を最終の値として使う（Gemini の判断）。理由は 2 つ。

- Task 4 はキャッシュを温めるだけで、判定を変えない。
- 劣勢演出の罠の床（hp 1%）は、ローカル設定の `min_own_hp=0.01` がすでに同じ床を掛けている。19路では効かない。

第2世代の前の記録は smoke＋19a＋19b（9 局 885 手番）。集計は `v2-final-stats-19-20261221.txt`。

| 項目 | 第2世代の前 | Task 3（＝最終） |
|---|---|---|
| 一致率（on / off2） | 29.3 / 36.5% | 32.4 / 37.9% |
| 束の効果 on − off2（局ごと平均 [95%]） | −6.7 [−8.5, −5.1] | −4.6 [−8.3, −0.7] |
| 　110 手まで ／ 110 手から | −3.1 ／ −13.6 | +2.5 ／ −16.4 |
| E/手番（on / off2） | 2.51 / 2.41 | 2.62 / 2.44 |
| 劣勢演出の罠（回） | 1 | 7（hp はすべて 1.3% 以上） |
| 序盤の劣勢（回・find >= 0.5・E） | 218・39・1.92 | 170・3・2.48 |
| 罠を壊す手（TRAP_KEEP_19）<br>序盤の劣勢／差し替え／勝勢の差し替え | 22 / 2 / 11 | 3 / 3 / 3 |
| 通常の罠（hp < 5% / 平均 hp） | 143/298・0.188 | 99/283・0.241 |

劣勢演出の罠の自然さの加点で手が入れ替わるかも、オフラインで確かめた。Task 3 の 7 手番のうち、帯の中に候補が 2 つ以上あったのは 1 手番（185814@42）だけで、加点の後も同じ手（F3）を選ぶ。

### 11.4 盤面監視の着手時間（Task 4 の前 `e4bbb77e` と後 `f9ec02b7`）

条件:

- 計測は `v2_watch_flow.py` で行った。`enigma-floor-first/watch_flow.py` の写しに、手番ごとの経路（`ring_decision`）と直前の AI の手番の経路を記録する部分を足したもの。
- 盤と局面:
  - 19路。`sgf19/` から置石の無い 5 局を使った。
  - 各局とも 20 手目から、AI の手番を 44 回ずつ打つ（2 つの版で計 440 手番）。
- 相手役: humanSL 9段の手を確率どおりに引き、3 秒後に打つ。
- 先読みあり。設定はローカルの難解＋19路と同じ（束 ON・序盤の劣勢 110 手・劣勢演出 100 手・序盤を速く打つ 12 手）。
- 旧版は `e4bbb77e` の `ai.py` を読み込む。腕の順は局ごとに入れ替え、各腕の前に `clear_cache` する。
- 2 つの版の碁は途中から別の碁になる。なので手番の種類ごとの数は揃わない。

時間の内訳:

- root: 相手の着手から通常解析の完了まで。先読みが当たると短い。
- gen: 着手決定（`generate_move`）。
- total: root と gen の合計。

記録: `v2-watch-flow-20261221.json`、集計 `v2_watch_flow_agg.py` → `v2-watch-flow-agg-20261221.txt`。

| 手番 | Task 4 の前 | Task 4 の後 |
|---|---|---|
| 全手番 total（中央値 / p90 / 2 秒以上） | 0.99 / 2.23 秒 / 30 回（n 220） | 0.73 / 2.12 秒 / 22 回（n 220） |
| 全手番 total の平均（そのまま / 手番の構成を前に揃えて） | 1.13 秒 / 1.13 秒 | 0.97 秒 / **0.96〜0.97 秒** |
| 手番の構成を前に揃えた中央値（直前の経路で層別 / 自分の経路で層別） | 0.96 / 0.94 秒 | 0.80 / 0.90 秒 |
| 序盤の劣勢の直後: root 中央値 | 0.65 秒（n 98） | **0.36 秒**（n 75） |
| 　root < 0.3 秒 / 0.8 秒以上 | 38% / 44% | 45% / 35% |
| 　total 中央値 / 2 秒以上 | 1.27 秒 / 20 回 | 0.99 秒 / 11 回 |
| 参考: 最善手の直後の root < 0.3 秒 | 73% | 76% |
| 最善手を打つ手番の gen 中央値 | 0.33 秒（n 70） | **0.07 秒**（n 80） |
| 難解（赤）total（中央値 / p90 / 2 秒以上） | 0.81 / 2.09 秒 / 7 回（n 60） | 0.77 / **2.90** 秒 / **12** 回（n 51） |
| 　劣勢演出の罠を打った手番を除く | 0.79 / 1.82 秒 / 4 回（n 57） | 0.62 / 2.50 秒 / 7 回（n 43） |
| 劣勢演出の罠を打つ手番の gen 中央値 | 1.00 秒（n 8） | 1.38 秒（n 17） |

**生の中央値 0.99 → 0.73 秒には、手番の構成の違いが混ざっている。** 2 つの版は別の碁を打ったので、構成が違う。

- 自分の経路: 序盤の劣勢 102 → 77、最善手 70 → 80、劣勢演出の罠 8 → 17。
- 輪の区分: 明らか 26 → 39。

構成を前の版に揃えると、全体の平均は 1.13 → 0.97 秒で、短縮は残る。ただし中央値の短縮は小さくなり、自分の経路で層別すると 0.94 → 0.90 秒。

同じ種類の手番どうしで比べて確かに速くなったのは、次の 2 つ。

- 序盤の劣勢の直後の手番で、先読みが当たるようになった。root の中央値は 0.65 → 0.36 秒で、Task 4 が足した先読みの分にあたる。
- 最善手を打つ手番の着手決定は、0.33 → 0.07 秒になった（total 0.68 → 0.37 秒）。wave2 が親 humanSL と注入 9段候補を温めた分と推測している（キャッシュの当たりは測っていない）。

ほかの経路の手番はほぼ変わらない（序盤の劣勢 1.02 → 1.17 秒・外し 0.86 → 0.90 秒・劣勢演出の罠 1.71 → 1.79 秒、どれも total の中央値）。

**序盤の劣勢の直後でも、先読みの当たりは低い。** root < 0.3 秒は 45% で、最善手の直後（76%）よりかなり低い。劣勢演出の罠の直後も 35% と低い。理由は未調査。

**難解（赤）の手番が速くなったとは言えない。** 中央値は 0.81 → 0.77 秒だが、p90 は 2.09 → 2.90 秒、2 秒以上は 7 → 12 回に増えた。12 回の内訳は次のとおり。

- 5 回は劣勢演出の罠を打った手番。
  - この経路は、両版とも着手決定に 1.0〜1.4 秒前後かかる。
  - 新しい版の碁では、この経路をたまたま 8 → 17 回打った。
- 残り 7 回は 1 局（`game_20261220_042245`）の序盤の劣勢の手番（47〜87 手）。
  - どれも root が約 1 秒で、先読みが外れていた。

難解の区分は n が 51〜60 と小さく、2 つの版が別の碁になるぶん揺れも大きい。

### 11.5 13路の自己対局 A/B（第2世代の前 `40f65eac` と最終版 `f9ec02b7`）

条件は次のとおり。両アームとも run.json で、git head が違い dirty でないこと、束 ON で劣勢演出 50 手が入っていることを確かめた。

- `python -m katrain_debug.selfplay run --size 13 --ranks rank_5d,rank_9d --pairs 24 --seed-base 5000 --resign-model lead --resign-lead 30:30 --opp-pool opponent_pool_13.json`
- 設定はローカルの難解＋13路: 束 ON（目標正確度 50・余剰リード 8・本命見送り 90%）、劣勢演出 50 手、序盤の劣勢 50 手、自然さの床 0.1%
- 旧版は 40f65eac の worktree を `PYTHONPATH` で指して走らせた。`katrain_debug` と相手プールは 2 つのコミットの間で同一

正確度は `v2_selfplay_acc.py` で出した。保存 SGF に保存された解析を読み込み、本物の `game_report` を WATCH 木で計算する。一致率は games.jsonl の own_top1 と 48 局すべて一致した。対の集計は `v2_selfplay_pair.py` で、seed で対にし、ブートストラップで 95% 区間を出した。

記録:

- `v2-selfplay-13-pair-20261221.txt`
- `v2-selfplay-13-summary-20261221.txt`（summarize と deficit_report）
- `v2-selfplay-13-acc-{old,new}-20261221.json`

| 項目 | 前 | 最終版 | 差 [95%] |
|---|---|---|---|
| ① 勝敗 | 21勝2敗1持碁 | **24勝0敗** | 勝率 +10.4pt [0, +22.9] |
| ① 終局のリード（AI 視点） | +25.6 | +29.5 | +3.9 [−4.5, +12.2] |
| ② 相手の実損失/手（WATCH） | 1.34 | 1.36 | +0.02 [−0.29, +0.33] |
| 相手の一致率 | 30.1% | 28.4% | −1.7 [−6.6, +3.6] |
| ③ 自分の一致率（game_report） | 37.6% | 39.6% | +2.0 [−2.3, +6.2] |
| ③ 自分の正確度（game_report） | 70.4 | 69.5 | −1.0 [−6.0, +4.3] |
| ④ 劣勢に入った局（50 手まで・リード <= −1 / −3 / −5） | 19 / 15 / 13 | 17 / 12 / 8 | — |
| ④ 50 手までのリード <= −1 の手番の割合 | 28.3% | 22.2% | −6.2 [−20.0, +6.7] |
| ④ 50 手までの最小リードの平均 | −5.1 | −3.6 | +1.5 [−0.3, +3.3] |
| ④ 序盤の劣勢（回/局） | 11.8 | 7.6 | −4.2 [−5.7, −2.8] |
| ④ 劣勢演出の罠（回/局） | 0.08（計 2） | 0.46（計 11） | +0.38 [+0.08, +0.71] |
| 余剰リードの罠の追加読み（回/局） | 0 | 1.96 | 旧版には無い |

- **勝敗は悪くなっていない。** 前の 2 敗 1 持碁は、どれも 9段相手の接戦。24 対で 0 をまたがない差ではない。Wilcoxon p = 0.08 で、片側に寄っただけと読む。
- **相手の実損失/手は変わらない。** 罠を壊さないようにしても、劣勢演出の罠が増えても、相手が払う目数は 24 対では動いていない。
- **一致率は下がっていない（+2.0pt）。** 実戦の同じ局面の比較（on 同士 +2.2pt・束の効果 −5.0 → −1.3pt）と同じ向き。第2世代は、罠を壊す差し替えと受けやすい序盤の劣勢を止めた。その代わりに一致率を少し戻す交換になった。
- **劣勢に入る局は減った。** 序盤の劣勢を打つ回数が 284 → 183 回（−36%）に減ったため。受けやすい手を打たなくなったので、打てる手番が減った。劣勢 5 目以上の局は 13 → 8。劣勢演出の罠は 2 → 11 回に増えたが、1 局 0.5 回に届かない。
- 同じ seed でも、2 つの版の局は数手で別の碁になる。対にしても揺れはほとんど減らない。この 24 対の一致率の差の 95% 区間は半幅が約 4pt ある。

### 11.6 §4 の判定基準

| 基準 | 結果 | 判定 |
|---|---|---|
| ① 罠を壊す手（`best_E >= 1.0` で `E < 0.70 × best_E`）が 0 | 0.7 の規則では 0 にならない。13路 10・19路 24。差し替えの出口に、0.7 規則に掛かる手がまだある。<br>緩めた `TRAP_KEEP`（13路 0.5 × min(·, 2.5)・19路 0.6 × min(·, 3.0)）で数えると 13路 3・19路 9。第2世代の前は 13路 13・19路 35 | **緩めた基準で合意のうえ、ほぼ達成**（Gemini と合意済み。13路の緩和 §7・19路の天井 §9.1） |
| ② 序盤の劣勢の受けやすい手（find >= 0.5）が数件以下 | 13路 38 → 3・19路 39 → 3 | **達成** |
| ③ 通常の罠の hp < 5% が減り、平均 hp が上がる | 19路は 143/298 → 99/283、平均 0.188 → 0.241。<br>13路は平均 0.175 → 0.191 に上がったが、hp < 5% は 67 → 71 で減っていない | **19路は達成・13路は平均だけ** |
| ④ 13路のリード 20 目以上とヨセの一致率・正確度が `7eeef06a` より明確に下がる | リード 20〜50: 57.3% / 72.0 → 最終版 56.1% / 66.4。<br>ヨセ: 50.4% / 89.4 → 54.7% / 86.1。<br>自己対局でも一致率は下がらない（+2.0pt） | **未達**。7eeef06a の 57.3% / 72.0 は劣勢演出の無い設定の値。同じ設定（劣勢演出 50 手）の第2世代の前の 55.7% / 66.9 と比べると、一致率も正確度も動いていない。自己対局の正確度も −1.0 [−6.0, +4.3] で変わらない |
| ⑤ E/手番が落ちない | 13路 1.90 → 1.94・19路 2.51 → 2.62（on）。off2 との差も保つ | **達成** |
| §4-2 自己対局で勝率・相手の損失/手・game_report の一致率と正確度が改善または維持 | 勝率 21-2-1 → 24-0。<br>相手の損失 1.34 → 1.36。<br>一致率 37.6 → 39.6%。<br>正確度 70.4 → 69.5 | **勝敗と相手の損失は維持。** 一致率の下げは無い |
| §4-3 難解（赤）手番の着手決定時間が短くなる | 全体の平均は、手番の構成を揃えても 1.13 → 0.97 秒。<br>難解は中央値 0.81 → 0.77 秒、p90 2.09 → 2.90 秒 | **全体は短縮・難解は未確認**（§11.4。短縮は最善手の手番と序盤の劣勢の直後の手番から） |

### 11.7 読み方と残ること

- 第2世代は、「罠の鋭さ」と「受けやすい損な手を打たない」では狙いを果たした。①（緩めた基準）・②・⑤ を満たす。
- 「一致率を下げる」（④）は果たせなかった。罠を壊す差し替えと受けやすい序盤の劣勢を止めると、その手番は最善手に戻る。その分（13路 約 2pt）が、ほかの変更の下げ幅を打ち消した。
- 束の下げは、ほぼ 50 手（13路）／110 手（19路）からの余剰リードの罠に集中している。
- 勝敗と相手の損失は悪くなっていない（24 対）。
- 盤面監視の着手は全体で速くなった（手番の構成を揃えた平均で 1.13 → 0.97 秒）。速くなったのは最善手の手番と序盤の劣勢の直後の手番で、難解（赤）の手番が速くなったとは言えない。序盤の劣勢と劣勢演出の罠の直後に先読みが当たりにくい（45%・35%。最善手の直後は 76%）理由も未調査。
- 一致率をさらに下げる手立てとして残っているのは、次の 2 つ。
  - 保留中の案: 19路で 110 手の後も 20 目以上リードの間は序盤の劣勢を続ける（−1.5 手/局の見込み・未実装）
  - 50 手までの窓の中で最善手が戻る分を、別の自然な手で埋めること
- 計測の経緯: 盤面監視の計測は、1 回目を Claude が誤って止めた。読み取りスレッドが拾って続けていた `clear_cache` 応答の KeyError を、止まったと読み違えた。自己対局の後に流し直した（§11.4 の値は 2 回目）。
