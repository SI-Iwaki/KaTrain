# 狩猟・狩猟一致率低減

## 狩猟戦略（HuntStrategy）

独立した戦略（`ai:hunt`）。序盤から相手の勢力圏に積極的に侵入し、弱い石群を集中攻撃する攻撃型モード。ownershipベースの侵入対象と石グループターゲットを統合して常に攻め続ける。対応盤面: 19路・13路（9路は非対応）。

**着手選択**: 2段階クエリ方式（humanSL 9段固定）。重み = `humanPolicy × proximity × intensity × territory_avoid × focus_penalty`（侵入/攻撃時）/ `humanPolicy × territory_avoid`（対象なし時）。proximity のstddevは侵入対象と石グループで別パラメータ。intensityは侵入対象ならopp_strength、石グループならinstability。territory_avoidは自陣回避ペナルティ（`max(0.1, 1.0 - max(0.0, own_ownership))`、自分の確定地で重み90%減）。安全弁・タイブレーク・エンドゲーム処理あり。

**フェーズ**: Invade（侵入対象のみ）→ Hunt（侵入+石グループ）→ Endgame。石グループターゲットの有無で自動切替。

**ターゲット検出**: 石グループは `find_targets()`（SiegeStrategyと共有）で毎手再評価。侵入対象はownershipグリッドから毎手抽出（`hunt_invasion_min` 〜 `hunt_invasion_max` の範囲）。

既定値は**全盤共通**（＝同梱 config.json の値）。2026-09-18 まではこの表に「デフォルト(13路)」列（4.0 / 4 / 2.5 / 6.0 / 5.0）があったが、`self.settings` は config の `ai/ai:hunt` セクションそのもので、config が全キーを19路の値で持つため**コード側の13路既定は実装当初（2026-04-10）から一度も効いていなかった**（`katrain_debug` の13路局面で `max_loss=6.0, min_group=5, prox_stddev=3.0, inv_max_loss=8.0, focus_stddev=7.0` を確認）。ユーザー判断で文書を実際の挙動に合わせ、コードからも削除した（挙動不変）。例外は hunt_diverge の注意フォーカス（`hunt_focus_stddev` の行と次節）。盤ごとに値を変えるなら盤別キーにする（`ai-settings-gui.md`「ai.py での設定読み取り」）。

| パラメータ | デフォルト | 備考 |
|---|---|---|
| hunt_max_loss | 6.0 | 石群攻撃時の許容最大損失（目） |
| hunt_min_group_size | 5 | ターゲット最小グループサイズ |
| hunt_proximity_stddev | 3.0 | 石群攻撃の近接重みの標準偏差 |
| hunt_instability_min | 0.3 | ターゲット判定の最小不安定度 |
| hunt_invasion_max_loss | 8.0 | 侵入時の許容最大損失（目） |
| hunt_invasion_min | 0.2 | 侵入対象ownership強度の下限 |
| hunt_invasion_max | 0.7 | 侵入対象ownership強度の上限 |
| hunt_invasion_proximity_stddev | 3.0 | 侵入用の近接重みの標準偏差 |
| hunt_invasion_temperature | 1.5 | 侵入フェーズの選択温度（1.0/1.5/2.0、高い＝分散） |
| hunt_focus_stddev | 7.0 | 注意フォーカスの広がり（Gaussian標準偏差）。直前手と最も不安定なターゲットの重心を中心に、遠い手をペナルティする。小さい＝集中、大きい＝緩やか。floor=0.05。**hunt_diverge は config にこのキーが無く、コード既定（13路以下 5.0 / 19路 7.0＝`hunt_default_focus_stddev`）で固定**＝コード側の盤別既定で唯一効いているもの |
| hunt_endgame_move | 200 | 19路盤でヨセモードに切り替える手数（19路盤のみ。13路以下は `ceil(0.5×盤面マス数)` 固定） |
| hunt_pursue_enabled | true | 攻め合い追撃。相手が勝負手を打った場合、手抜きせず詰め手を継続する（GUI: チェックボックス） |
| hunt_pursue_proximity | 2 | 勝負手判定の近接距離（Chebyshev距離、路）。config.json手動編集のみ |
| hunt_pursue_min_liberties | 3 | この数以上のリバティなら無条件追撃。config.json手動編集のみ |
| hunt_pursue_ownership_threshold | 0.85 | ownership確信度の閾値（石群サイズ≥10で+0.05、≥15で+0.10）。config.json手動編集のみ |
| hunt_winning_suppress_enabled | false | 勝勢時の最善手weight抑制。15目以上リードでKataGo最善手のweight×0.3（GUI: チェックボックス） |
| hunt_dead_stone_avoid_enabled | true | 死石周辺の無駄手抑制。ownership × player_sign < -0.85 の自石または4近傍で loss > 0.5 の候補手を weight × 0.05 に減衰（GUI: チェックボックス） |

**スコア適応型損失制御（ハードコード）**: 劣勢時（`score_lead < -6.0`）は `hunt_max_loss` と `hunt_invasion_max_loss` を `min(設定値, 4.0)` にキャップ。段階的緩和も4.0でキャップされ、候補がなければ即failsafe（最善手選択）。

## 狩猟一致率低減戦略（HuntDivergenceStrategy / `ai:hunt_diverge`）

`HuntStrategy` のサブクラスで、パラメータは狩猟戦略と共通（`hunt_max_loss` /
`hunt_min_group_size` / `hunt_proximity_stddev` / `hunt_instability_min` /
`hunt_invasion_*` / `hunt_endgame_move` / `hunt_pursue_enabled` /
`hunt_winning_suppress_enabled`）。**狩猟戦略にあって hunt_diverge の config に無いキー**は
`hunt_invasion_temperature` / `hunt_focus_stddev` / `hunt_dead_stone_avoid_enabled`。
温度は `_select_final_move` を丸ごと上書きして温度サンプリングを使わないので無関係だが、
**注意フォーカスと死石回避は継承した `generate_move` でそのまま動く**（キーが無いのでコード既定で
固定＝フォーカスの σ は 13路以下 5.0 / 19路 7.0〈`hunt_default_focus_stddev`〉、死石回避は ON。
GUI に項目は無い）。2026-09-18 までは「温度を使わないので3つとも無い」と書いていたが誤り。

固有パラメータは Best-move dodge の2つだけ:

| パラメータ | パッケージ既定 | ローカル既定 | 説明 |
|---|---|---|---|
| `hunt_dodge_max_loss` | 1.0 | **0.5** | 差し替え先として許す損失の上限（目）。これを超える代替手は使わない |
| `hunt_dodge_top_n` | 3 | 3 | 差し替え先を探す **combined weight 上位N手**の範囲 |

（`hunt_winning_suppress_enabled` もローカルは **true**、パッケージ既定は false）

**Best-move dodge の動作**（`_select_final_move`）: 温度なしの weighted selection で
選ばれた手が KataGo 最善手だったときだけ発動し、「損失 <= `hunt_dodge_max_loss`」かつ
「combined weight 上位 `hunt_dodge_top_n` 位以内」の非最善手のうち**損失最小**の手へ差し替える。
該当が無ければ最善手のまま（ログ `Best-move dodge: no alternative`）。

**順位は必ず combined weight で取る**（`weight_by_gtp` = proximity/intensity 込み）。
生 humanPolicy で順位を付けると攻撃対象から遠い手に差し替わり棋風が崩れる
（`.claude/rules/ai-core.md`「やってはいけないこと」参照）。

**確認**: ログの `[HuntDivergenceStrategy] Best-move dodge:` 行。
spec は `docs/superpowers/specs/2026-04-11-hunt-divergence-strategy-design.md`。
