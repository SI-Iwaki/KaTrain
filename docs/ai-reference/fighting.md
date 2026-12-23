# 力戦派

力戦派には複雑化モード `complex`（切りボーナス＋リード適応の損失予算ゲートで盤面を紛れさせる）を追加。力戦派の human/complex の悪手フィルタ閾値は **9路と13/19路・序盤と中盤以降で独立した GUI スライダー**（`fighting_human_*_max_loss` / `complexity_*_max_loss_9`、解決は共有純関数 `_fighting_loss_thresholds`）で、既定値は従来のハードコード値と同一。`fighting_max_loss` は scoreloss 専用で human/complex には効かない。

## 力戦派モード（FightingStrategy）

| パラメータ | デフォルト値 | 備考 |
|---|---|---|
| fighting_mode | "classic" | "classic" / "scoreloss" / "human" |
| fighting_max_loss | 3.0 | scorelossモード専用の悪手フィルタ閾値（目数） |
| force_tengen_opening | false | ONで黒番初手のみ天元に打つ |
| fighting_invasion_bonus | 1.0 | 相手地への侵入手の重みボーナス（全モード共通、最大5.0） |
| fighting_contact_boost | 1.0 | 相手石への接触手（距離1）の重みブースト（全モード共通、最大5.0） |
| fighting_chaos_relax | 0.0 | humanモード: 相手地への接触手の悪手閾値を緩和する目数（最大3.0） |
| unsettled_power | 2.0 | 未確定地への重み指数（大きいほど未確定地に集中） |
| proximity_stddev | 3.0 | 相手石への近接重みの標準偏差（小さいほど近距離に集中、最小2.0） |

human/complex モードの悪手フィルタ閾値は **GUI 調整可能**（`fighting_max_loss` は無効＝scoreloss 専用）。盤面サイズ×フェーズで独立したキーを引く（`_fighting_loss_thresholds`）。

| パラメータ | デフォルト | 選択肢 | 適用 |
|---|---|---|---|
| fighting_human_opening_max_loss | 2.8 | 0.5〜6.0（0.5刻み＋2.8） | 13/19路・序盤 |
| fighting_human_max_loss | 5.6 | 1.0〜10.0（0.5刻み＋5.6） | 13/19路・中盤以降 |
| fighting_human_opening_max_loss_9 | 0.5 | 0.1〜2.0（0.1刻み） | 9路・序盤 |
| fighting_human_max_loss_9 | 3.3 | 0.5〜6.0（0.5刻み＋3.3） | 9路・中盤以降 |

序盤境界は `ceil(0.14 × 盤面マス数)`（19路=51 / 13路=24 / 9路=12）。安全弁は 4.0 固定なので、閾値を 4.0 超に**引き上げる**と最高重み候補が安全弁で最善手に巻き戻される（引き下げ用途では無害）。

### complexモード（複雑化）

接触戦の密度を最優先に盤面を複雑化する4つ目の `fighting_mode`。`human` モードのパイプライン（2段階クエリ・安全弁・タイブレーク）を再利用し、重み関数と悪手フィルタを差し替える。重み = 力戦重み（unsettled×proximity×contact_boost×invasion_bonus）× 切りボーナス。接触強調は既存 `fighting_contact_boost` を流用（complex時は 2.0〜3.0 推奨）。

悪手フィルタはリード適応: `loss < base閾値`(19路 NORMAL=5.6) は常に通過。`base ≤ loss < relaxed_cap` は「大差リード（current_lead ≥ complexity_lead_threshold）かつ 鋭い（scoreStdev ≥ complexity_sharpness_min）かつ 複雑（複雑さ重みが候補中最大の _COMPLEXITY_WEIGHT_FRAC 倍以上）」の3条件を満たす手のみ通過。`relaxed_cap` はリード差 `_COMPLEXITY_RAMP`(=10目) かけて base から complexity_max_loss まで線形上昇。complex時は安全弁閾値も relaxed_cap まで引き上げ、意図的な予算内損失を温存する。`complexity_base_max_loss`（既定5.6）でリードに関係なく常時このゲート付き帯を上限N目まで開ける。実効上限 = `max(complexity_base_max_loss, lead適応 relaxed_cap)` で動作する。`fighting_max_loss` は scoreloss 専用で complex には無効。

| パラメータ | デフォルト | 選択肢 | 備考 |
|---|---|---|---|
| complexity_cut_boost | 2.0 | 1.0/1.5/2.0/3.0/5.0 | 切り点（相手chain2つ以上隣接）の重みブースト |
| complexity_lead_threshold | 15.0 | 5/10/15/20/25/30 | この目数以上リードで損失緩和を解禁 |
| complexity_base_max_loss | 5.6 | 1.0〜10.0（0.5刻み＋5.6） | **13/19路専用**。互角〜劣勢でも開放するゲート付き帯の上限（目）。既定5.6=現状維持。効く上限=max(これ, relaxed_cap)。**無条件帯の上限（fighting_human_max_loss）と同じ値にすると互角時は上乗せなし**、それより高いと互角でも差分ぶんゲート付き帯が開く |
| complexity_max_loss | 10.0 | 1.0〜12.0（0.5刻み） | **13/19路専用**。緩和時の損失上限（`lead_threshold` 到達後、リード差10目かけて base→max へ線形上昇） |
| complexity_base_max_loss_9 | 3.3 | 0.5〜6.0（0.5刻み＋3.3） | 9路版。従来は盤面非依存だったため9路に13/19路向けの値が漏れていた |
| complexity_max_loss_9 | 6.0 | 1.0〜10.0（0.5刻み） | 9路版。同上 |

スライダー候補値は `_half_steps()`（`constants.py`）で生成する。**候補値に無い数値もテキストボックスに直接入力すれば保存される**が（`LabelledSelectionSlider.input_value` が `float(textbox.text)` を返す）、`SelectionSlider.set_from_pos` はクリック／ドラッグのたびに `on_change` を発火してテキストを最寄り候補値で上書きするため、そのスライダーを一度でも触ると入力値は失われる。**常用する値は候補値に入れること**。
| complexity_sharpness_min | 3.0 | 1/2/3/4/5/7/10 | 緩和バンド通過に必要な scoreStdev（要GUI校正） |

ハードコード定数: `_COMPLEXITY_WEIGHT_FRAC=0.5`（複雑さ重みフロア比）/ `_COMPLEXITY_RAMP=10.0`（relaxed_cap の上昇幅、目）。純関数（`_count_cut_adjacency` / `_apply_cut_boost` / `_complexity_relaxed_cap` / `_passes_complexity_gate` / `_complexity_loss_filter`）は `tests/test_fighting_complexity.py` でユニットテスト済み。検証は GUI 実戦（batch評価では複雑化は測れない）。Spec: docs/superpowers/specs/2026-05-30-fighting-complexity-design.md
