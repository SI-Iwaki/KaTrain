# 難解＋（13/19路）第2世代コアロジック刷新 段階的実装プラン

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

日付: 2026-12-21
状態: Task 1〜5 完了（2026-12-21）。実装と計測の記録は spec の §7〜§11。下のチェックボックスは更新していない。
対象: `ai:enigma13plus` / `ai:enigma19plus`（`_report_lowering_active()` が `True` のときのみ有効）
**Spec（正本）:** `docs/superpowers/specs/2026-12-21-enigma-plus-v2-core-logic-design.md`

**Goal:** 難解＋（13/19路）の5つの根本問題（罠破壊抜け穴・大差/ヨセの余剰消費ブレーキ・`own_rare` による低自然度偏り・`deficit` の甘手混入と `underdog` 餓死・先読み漏れ）を、1タスクずつ独立にテスト・オフライン検算・コミットできる5段階に分けて刷新する。

**Tech Stack:** Python 3.12・pytest・KaTrain（`katrain/core/ai.py`）・KataGo 検証スクリプト（`report_lowering_stock.py` / `watch_flow.py` / `katrain_debug.selfplay`）。

## Global Constraints

1. **CRLF・未整形の `katrain/core/ai.py` を壊さない**: 編集は差分のみ外科的に行う（`black` 等でファイル全体を再整形しない）。PostToolUse の black フックが効く環境では python の CRLF パッチスクリプト経由で書き換えること。
2. **同梱既定値（OFF）のビット同一性**: パッケージ `katrain/config.json` の既定値（`target_accuracy=0`, `surplus_trap_max_loss=0.0`, `forced_hp_guard=0.7`）では、既存挙動と1ビットも変えない。GUI 設定キーは新設しない（`EnigmaDeficitMixin.DEFICIT_DEFAULTS` の3キー構成も厳守）。
3. **既存ログプレフィックスの保存**: `Report fallback: played` / `Terminal swap: played` / `Deficit swap: played` / `Deficit: played` / `Natural: played` / `Deviate: played` / `Gamble: played` / `Underdog: played` / `Overdraft: played` / `Near: played` を変更しない。
4. **Windows PowerShell / Kivy 注意**: サンドボックスや CLI から KaTrain/Kivy を import するときは `KIVY_NO_ARGS=1` を設定し、標準出力は ASCII 安全にする。実戦中の KaTrain と同時に KataGo を起動しない。
5. **コミット規約**: 日本語の Conventional Commits 形式（`feat(enigma): ...` / `perf(enigma): ...` / `docs(enigma): ...`）。Task 1〜4 は KataGo 不要で高速に単体テスト＋オフライン検算を回してからコミットする。
6. **ローカル設定 `C:\Users\iwaki\.katrain\config.json`・`analysis_config.cfg`・`katago.exe` は変更しない**。

---

## Task 1（Stage 1）: 罠破壊ゼロ化＋大差・ヨセ余剰リード連続消費解放（改修4＋改修3）

**Files:**
- Modify: `katrain/core/ai.py`
  - `ENIGMA_REPORT_*` 定数群（`ai.py:2150-2166` 付近）
  - 新純関数: `enigma_surplus_cap` / `enigma_surplus_probe_picks`（`enigma_report_fallback_pick` 直前、`ai.py:3046` 付近）
  - 更新: `enigma_report_fallback_pick`（`ai.py:3047-3170`）
  - 更新: `Enigma9Strategy._generate_move`（`ai.py:4542-4776` 付近の `surplus_picks` / `verified_cap` / `Reserve` ルーティング、`ai.py:4911-4942` の `_winning_natural` 罠保持ガード）
- Test: `tests/test_ai_enigma_report_lowering.py`

**Interfaces:**
- Produces:
  - `ENIGMA_REPORT_SURPLUS_RATE = 0.65`
  - `ENIGMA_REPORT_SURPLUS_YOSE_RATE = 0.55`
  - `ENIGMA_REPORT_SURPLUS_E_RATIO = 0.70`
  - `ENIGMA_REPORT_SURPLUS_PROBES = 4`
  - `enigma_surplus_cap(lead, surplus_max_loss, surplus_reserve, *, in_yose=False, cap=None, aim_jigo=False) -> float`
  - `enigma_surplus_probe_picks(candidates, best_gtp, taken, cap, surplus_cap, own_hp_of, min_wr, k=ENIGMA_REPORT_SURPLUS_PROBES) -> list[dict]`

- [ ] **Step 1: 失敗するテストを書く＋既存1境界を更新**（`tests/test_ai_enigma_report_lowering.py`）
  - `TestReportLoweringSettings::test_13plus_uses_6_point_surplus_reserve`（159〜167行）は旧 `rate=0.35` 前提（`lead=18.0`）なので、新 `rate=0.65` 用に `best_big` `lead_after=13.0`, `trap_big` `loss=4.0, lead_after=9.0`, `lead=13.0` へ更新（19路 `reserve=10.0` → `9.0 < 10.0` で `None`、13路 `reserve=6.0` → `cap=4.55 >= 4.0, lead_after=9.0 >= 6.0` で `"TRAP"`）。
  - 追加テスト:
    - `test_surplus_cap_scales_above_base_and_ignores_need_acc_drop`: リード `+90`, `surplus_reserve=10.0`, `surplus_max_loss=12.0` → `dyn_max=18.0`、ヨセは `rate=0.55`、非ヨセは `0.65`、`aim_jigo=True` は `cap` で頭打ち。
    - `test_fallback_no_longer_clamps_to_2_5_when_acc_target_met`: `need_acc_drop=False` でも高効率罠（例: `loss=4.2, e=6.3, best_e=5.2, find=0.0`）が選ばれること。
    - `test_fallback_zero_trap_destruction_property_1000_trials`: 固定 seed でランダム入力 1,000 件を生成し、`best_e >= 0.5` の全ケースで `pick is None or pick["e"] >= 0.70 * best_e - 1e-9` が成立すること。
    - `test_unhuman_best_non_trap_allows_minus_0_20_with_find_le_0_50`: `best_e=0.30, best_hp=0.02` で `alt_e=0.20, find=0.30` は採用、`alt_e=0.05` や `find=0.60` は不採用。
    - `test_surplus_picks_routed_to_verified_all_only_and_preserve_verified_cap`: 13路ヨセ（`cap=1.5, lead=25.0, surplus_max_loss=8.0`）で `(1.5, surplus_cap]` の候補（`own_hp >= 0.05`）が `surplus_picks` 経由でプローブされ、`scored` には入らず `verified_all` にのみ入り、`< 0.05` の低 `hp` 候補はプローブされないこと。
    - `test_winning_natural_does_not_destroy_trap_when_report_active`: `report_active=True` かつ `winning_natural_lead=10.0, winning_natural_loss=2.0` のとき、`best_e=2.5` に対して `e=1.0` の自然手は `_winning_natural` で選ばれないこと（`report_active=False` は従来どおり `trap_e=math.inf`）。
- [ ] **Step 2: 実装する**（`katrain/core/ai.py`）
  - 定数 `ENIGMA_REPORT_SURPLUS_RATE = 0.65`, `ENIGMA_REPORT_SURPLUS_YOSE_RATE = 0.55`, `ENIGMA_REPORT_SURPLUS_E_RATIO = 0.70`, `ENIGMA_REPORT_SURPLUS_PROBES = 4` を更新／追加。
  - `enigma_surplus_cap` と `enigma_surplus_probe_picks` を実装。
  - `enigma_report_fallback_pick` を改修4の条件へ更新（`best_e >= 0.5` は厳格 `0.70 * best_e`、`best_e < 0.5` は `best_e - ENIGMA9_MIN_DELTA_E` かつ `find <= 0.50`、分岐(1a)の `or loss <= 2.5` 抜け穴削除、分岐(1b)の `best_e < 0.8` 余剰消化追加、`need_acc_drop=False` の `2.5` クランプ撤廃、`semi_forced` の `min(best_e, 4.0)` 頭打ち撤廃）。
  - `_generate_move` に以下を接続:
    - `surplus_cap` を `ai.py:4542` の手前で算出。
    - `surplus_picks = enigma_surplus_probe_picks(...)` を `enigma_inject_human_candidates` の **前** に実行し、`existing_gtps` に `surplus_picks` を含める。余剰 `>= 6.0` のとき注入 `top_k` を `6` にする。
    - プール空チェック `ai.py:4601` に `and not surplus_picks` を追加。
    - `probe_items` に `surplus_picks` を追加し、`verified_cap = max(cap, over_win[1] if over_win is not None else 0.0, surplus_trap_max_loss, surplus_cap)` とする。
    - `surplus_extra = {c["gtp"] for c in surplus_picks}` かつ `not over_route` の候補は `scored` に入れず `over_cap_drop = True`（`verified_all` の `Reserve` 専用）に振り分ける。
    - `ai.py:4913` の `_winning_natural` で `report_active=True` のときは `trap_e = math.inf` を無効化し、`best_entry["e"] >= ENIGMA9_NATURAL_TRAP_E` では `e >= 0.70 * best_entry["e"]` かつ `find <= max(0.35, best_entry["find"] + 0.05)` を課す。
- [ ] **Step 3: テスト実行**
  - `pytest tests/test_ai_enigma_report_lowering.py tests/test_ai_enigma_plus.py tests/test_ai_enigma_opening_deficit.py tests/test_ai_enigma_natural_floor.py tests/test_ai_enigma9.py -q`
- [ ] **Step 4: オフライン検算（KataGo 不要・数秒）**
  - 保存済み `docs/superpowers/specs/calibration-data/enigma-opening-deficit/extend-stock-{19,13}-20261220.json` に新 `enigma_report_fallback_pick` を通し、`best_e >= 1.0` で `e < 0.70 * best_e` が **0件**、`E` 平均上昇・`find` 低下・最小残リード `>= 10.0 / 6.0` を確認する。
- [ ] **Step 5: コミット**
  - `git add katrain/core/ai.py tests/test_ai_enigma_report_lowering.py`
  - コミット例: `feat(enigma): 難解＋の罠破壊をゼロ化し大差・ヨセの余剰リード消費を解放する`

---

## Task 2（Stage 2）: 中核スコア式の転換 — 擬装自然度ボーナス＋`reply_rare` 威力減衰＋「罠」輪マーク精緻化（改修1）

**Files:**
- Modify: `katrain/core/ai.py`
  - `ENIGMA_REPORT_*` 定数群
  - 新純関数: `enigma9_deceptive_natural_score`（`enigma9_net_score` 直後、`ai.py:2732` 付近）
  - 更新: `Enigma9Strategy._generate_move`（`ai.py:4753-4757` のスコアリング、`ai.py:3630, 4872, 4935, 4976, 5299` の `ring_decision["trap"]`）
- Test: `tests/test_ai_enigma_report_lowering.py`

**Interfaces:**
- Produces:
  - `ENIGMA_REPORT_W_DECEPTIVE_NAT = 0.45`
  - `ENIGMA_REPORT_NAT_HP_REF = 0.20`
  - `ENIGMA_REPORT_REPLY_RARE_E_REF = 1.0`
  - `ENIGMA_REPORT_FIND_GATE_START = 0.50`
  - `enigma9_deceptive_natural_score(loss, e_punish, reply_findability, own_hp, *, w_reply=ENIGMA9_W_REPLY_RARE, w_nat=ENIGMA_REPORT_W_DECEPTIVE_NAT, cost_weight=1.0, locality=1.0) -> float`

- [ ] **Step 1: 失敗するテストを書く**
  - 同じ `E`・同じ `loss`・同じ `find` で、`report_active=False`（`enigma9_net_score`）では `own_hp=0.012` が `own_hp=0.25` に勝つ一方、`report_active=True`（`enigma9_deceptive_natural_score`）では `own_hp=0.25` が `own_hp=0.012` に勝つこと。
  - `best_gtp` では `w_nat=0.0` で自然度ボーナスが付かないこと。
  - `E=0.35, find=0.10` の微差小技では `reply_rare` が `0.35` 倍に減衰し、`E=1.50, find=0.10` では `1.0` 倍のまま。
  - `find=0.85` 以上で `nat_term == 0.0`、`find <= 0.50` で満額。
  - `report_active=True` のとき、`delta_e >= 0.5` でも `find=0.55` なら `ring_decision["trap"] is False`、`find=0.45` なら `True`、絶対強罠（`e >= 2.0 and find <= 0.25`）でも `True`。
- [ ] **Step 2: 実装する**
  - `enigma9_deceptive_natural_score` を実装。
  - `_generate_move` の `ai.py:4753-4757` で `report_active=True` なら `enigma9_deceptive_natural_score(..., w_nat=0.0 if (c["gtp"] == best_gtp or in_yose) else ENIGMA_REPORT_W_DECEPTIVE_NAT, ...)` を呼び、`report_active=False` なら従来の `enigma9_net_score` を呼ぶ。
  - 小ヘルパー `_report_is_trap(delta_e, chosen_e, chosen_find)` を置き、`report_active=True` 時の `ring_decision["trap"]`（`ai.py:3630, 4872, 4935, 4976, 5299`）へ接続する（`report_active=False` は従来式）。
- [ ] **Step 3: テスト実行**
  - `pytest tests/test_ai_enigma_report_lowering.py tests/test_ai_enigma9.py tests/test_ai_enigma_natural_floor.py tests/test_ai_enigma_plus.py -q`
- [ ] **Step 4: オフライン検算（KataGo 不要・数秒）**
  - 保存済み `docs/superpowers/specs/calibration-data/enigma-natural-floor/{e19,e13}.json` で `own_hp < 5%` / `< 2%` の減少、`E`・`find`・外し率の維持、19路手動差し替え 6 件の解消率を確認する。
- [ ] **Step 5: コミット**
  - `git add katrain/core/ai.py tests/test_ai_enigma_report_lowering.py`
  - コミット例: `feat(enigma): 難解＋の挑戦者スコアを珍しさ加点から擬装自然度ボーナスへ転換する`

---

## Task 3（Stage 3）: `underdog` 優先統合＋難解度重み付き `enigma_deficit_pick`＋確定廃棄プローブ削減（改修2）

**Files:**
- Modify: `katrain/core/ai.py`
  - 更新: `enigma_deficit_pick(..., hard_mode=False)`（`ai.py:2887-2932`）
  - 追加: `Enigma9Strategy._defer_opening_deficit_for_underdog`（基底 `return False`）と `EnigmaDeficitMixin._defer_opening_deficit_for_underdog`（6条件 AND）
  - 更新: `EnigmaDeficitMixin._opening_deficit_move`（`ai.py:5182-5280`）: `getattr`/`setattr` によるキャッシュ **READ**・再利用、`report_active=True and best_hp >= 0.50` でのプローブ前 `CLEAR_MIN_HP (0.15)` 足切り、`hard_mode=report_active`
  - 更新: `Enigma9Strategy._generate_move`（`ai.py:4242, 4601, 4815`）
- Test: `tests/test_ai_enigma_report_lowering.py`（および `tests/test_ai_enigma_opening_deficit.py` の無修正全通過確認）

**Interfaces:**
- Produces:
  - `enigma_deficit_pick(entries, best_gtp, limit, max_loss=ENIGMA_DEFICIT_MAX_LOSS, semi_forced=False, hard_mode=False) -> tuple[dict | None, list[dict]]`
  - `EnigmaDeficitMixin._defer_opening_deficit_for_underdog(self, player) -> bool`

- [ ] **Step 1: 失敗するテストを書く**
  - `enigma_deficit_pick(..., hard_mode=False)` が現行テストケースでビット同一。
  - `hard_mode=True` で:
    - `best_e=1.5` に対し `e=0.8` の手は除外され、`e=1.1, find=0.25` の手は残ること。
    - `loss=4.0, find=0.65, e=0.3` の甘い損手が除外され、`loss=3.0, find=0.15, e=2.2` が選ばれること。
    - `hard_ok` が空かつ `best_e=0.4` のとき、`mild_ok`（`loss <= 2.5, find < 0.50`）が選ばれること。
  - `_defer_opening_deficit_for_underdog` が 6 条件のいずれか 1 つでも欠けると `False`（例: `underdog_until_move=0`, `depth < opening_humanstyle_moves`, `lead <= 0`, `report_active=False`, `endgame`）になること。
  - `deferred_deficit=True` の手番で `underdog` 資格手があれば `underdog` を返し、`o_pick is None` なら `_opening_deficit_move` が呼ばれてキャッシュを再利用（重複プローブ0本）すること。
  - `report_active=True and best_hp=0.55` のとき、`_opening_deficit_move` が `own_hp=0.12` をプローブせず `0.15` 以上の上位だけをプローブすること（`report_active=False` では従来どおりプローブして `guard dropped` に記録）。
- [ ] **Step 2: 実装する**
  - 仕様どおり `enigma_deficit_pick` / `_defer_opening_deficit_for_underdog` / `_opening_deficit_move` / `_generate_move` を実装。
  - **注意**: `_opening_deficit_move` 内の `_turn_parent_hp` / `_turn_probe_cache` アクセスはすべて `getattr` / `setattr` 経由にし、`test_ai_enigma_opening_deficit.py::TestHook` の直接呼び出しを壊さない。
- [ ] **Step 3: テスト実行**
  - `pytest tests/test_ai_enigma_report_lowering.py tests/test_ai_enigma_opening_deficit.py tests/test_ai_enigma_underdog.py tests/test_ai_enigma_plus.py -q`
- [ ] **Step 4: オフライン検算（KataGo 不要・数秒）**
  - 保存済み `docs/superpowers/specs/calibration-data/enigma-opening-deficit/deficit-swap-stock-{real,13-real}-20261220.json` に `hard_mode=True` を通し、`find >= 0.70` が **0件**・`best_e >= 1.0` での罠破壊が **0件**・平均 `E` 上昇を確認する。
- [ ] **Step 5: コミット**
  - `git add katrain/core/ai.py tests/test_ai_enigma_report_lowering.py`
  - コミット例: `feat(enigma): 難解＋で underdog を優先し序盤の劣勢を難解度重み付きに刷新する`

---

## Task 4（Stage 4）: 先読み（Ponder）完全同期＋`issue_wave2` 親 `humanSL`・注入9段候補ウォーミング（改修5）

**Files:**
- Modify: `katrain/core/ai.py`
  - `_opening_natural_move`（`ai.py:3704` 付近）
  - `_ponder_worker` の `issue_wave2`（`ai.py:4010-4044`）
  - `_opening_deficit_move`（`ai.py:5224, 5275` 付近）
  - `_deficit_swap`（`ai.py:5298` 付近）
- Test: `tests/test_ai_enigma_report_lowering.py`（および `tests/test_ai_enigma9.py::TestPonderWorker` の無修正全通過確認）

- [ ] **Step 1: 失敗するテストを書く**
  - `_opening_deficit_move` / `_deficit_swap` / `_opening_natural_move` が、`_opening_fast()=False` のとき `_start_ponder(gtp, probe, player)` を呼び、`_opening_fast()=True` のときは呼ばないこと。
  - `_ponder_worker` の `issue_wave2` で `report_active=True` のとき:
    - まず `child` への `humanSL 8v` クエリが 1 本出ること。
    - 返ってきた `humanPolicy` から注入候補が `targets` に加わり、`clean (500v) + hp (8v)` が発行されること。
    - `cancelled()`・`error_callback`・`humanPolicy` 欠損（`None` または `{}`）のいずれでも `done()` が**ちょうど 1 回だけ**呼ばれ、レーン漏れや `("own", gtp)` の飢餓が起きないこと。
    - `partial_result=True` は無視され二重発火しないこと。
- [ ] **Step 2: 実装する**
  - 3箇所に `if not self._opening_fast(): self._start_ponder(...)` を追加（`_opening_deficit_move` では `report_active` に関わらず `_turn_probe_cache` を `getattr`/`setattr` で更新）。
  - `issue_wave2` は `not self._report_lowering_active()` を 100% そのまま維持し、`True` 側のみ単発ラッチ `hp_done = [False]` / `called_done = [False]` 付きで親 `humanSL (8v)` ＋ 注入候補（`top_k=4`）を温める。
- [ ] **Step 3: テスト実行**
  - `pytest tests/test_ai_enigma_report_lowering.py tests/test_ai_enigma9.py tests/test_ai_enigma_opening_fast.py tests/test_ai_enigma_opening_deficit.py tests/test_ai_help_text.py -q`
- [ ] **Step 4: コミット**
  - `git add katrain/core/ai.py tests/test_ai_enigma_report_lowering.py`
  - コミット例: `perf(enigma): 難解＋の deficit/swap 先読み漏れを修正し wave2 で注入9段候補を温める`

---

## Task 5（Stage 5）: KataGo 統合実測（同一局面比較・着手速度・13路自己対局 A/B）＋ドキュメント更新

※ 実戦中の KaTrain を閉じてから実行すること（GPU 競合防止）。

- [ ] **Step 1: 同一局面4腕比較（19路9局・13路11局）**
  ```powershell
  $D = "docs/superpowers/specs/calibration-data/enigma-report-lowering"
  $env:PYTHONPATH = "."
  $env:PYTHONIOENCODING = "utf-8"
  python "$D/report_lowering_stock.py" --size 19 --out "$D/report-lowering-v2-19.json" ... # 棋譜と色は 2026-12-21-enigma-report-lowering-design.md §7 と同一
  python "$D/report_lowering_stock.py" --size 13 --out "$D/report-lowering-v2-13.json" ... # 同上
  python "$D/report_lowering_agg.py" 19 "$D/report-lowering-v2-19.json"
  python "$D/report_lowering_agg.py" 13 "$D/report-lowering-v2-13.json"
  ```
  合格基準（設計書 §4.1）:
  - ① `best_E >= 1.0` で `E < 0.70 * best_E` が `fallback`・`natural`・`deficit` で **0件**
  - ② `off-best` の `easy (find >= 0.50)` が大幅減少（特に `deficit`: 19路 `39 → 数件以下`、13路 `40 → 数件以下`）
  - ③ `trap` の `own_hp < 5%` / `< 2%` が減少し、平均 `own_hp` が上昇
  - ④ 13路 `lead >= 20` 帯・ヨセ帯の最善手一致率・正確度が `7eeef06a`（`57.3% / acc 72.0`）から明確に低下
  - ⑤ 全体の `E/turn` が同等以上
- [ ] **Step 2: 盤面監視フローの着手時間計測**
  - `docs/superpowers/specs/calibration-data/enigma-floor-first/watch_flow.py`（19路・相手考慮3秒・先読みあり）で、難解（赤）手番の着手決定時間短縮を確認する。
- [ ] **Step 3: 13路自己対局 A/B（展開と勝敗）**
  - `python -m katrain_debug.selfplay`（13路・`opponent_pool_13.json`・同じ seed 24対、`7eeef06a` 設定 vs 新実装）で、勝率・相手の損失/手・本物の `game_report` 一致率と正確度を確認する。
- [ ] **Step 4: 全関連テスト＆ドキュメント同期**
  - `pytest tests/ -k "enigma or opening_fast or ai_options or veil or parity or selfplay" -q`
  - `.claude/rules/ai-parameters.md`、`.claude/rules/ai-strategies.md`、`docs/manual/src/06f_ai_enigma.html`（→ `python tools/build_manual.py`）、必要に応じ `.po`（→ `python tools/compile_mo.py`）を更新。
  - 計測結果を新 spec に追記し、`docs/superpowers/specs/INDEX.md` の状態を `📝` → `🟢` に更新してコミットする。
