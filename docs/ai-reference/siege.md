# 攻城

## 攻城戦略（SiegeStrategy）

序盤は相手に地を譲り、中盤以降に不安定な大石群を攻めて逆転を狙う「背水の陣」モード。対応盤面: 19路・13路。

**着手選択**: HumanStyleStrategy/FightingStrategy (human) と同じ2段階クエリ方式。Stage 1でhumanPolicy（9段固定）を取得し、Stage 2のクリーンスコアでフィルタ。重み = `humanPolicy × 戦略重み`（concedeはconcede_score、attackはproximity × instability）。安全弁・タイブレーク・エンドゲーム処理あり。エンドゲーム閾値: `ceil(0.5 × 盤面マス数)`（19路=181手目）。

**フェーズ**: 序盤（Concede）→ 攻撃（Attack）。手数条件 + ターゲット存在で切替。60%経過で強制移行。

既定値は**全盤共通**（＝同梱 config.json の値）。2026-09-18 まではこの表に「デフォルト(13路)」列（25 / 4 / 3.0 / 4.0 / 2.5）があったが、`self.settings` は config の `ai/ai:siege` セクションそのもので、config が全キーを19路の値で持つため**コード側の13路既定は実装当初（2026-04-09）から一度も効いていなかった**（`katrain_debug` の13路局面で `transition=40, min_group=5, concede_loss=4.0, max_loss=5.0, prox_std=3.0` を確認）。ユーザー判断で文書を実際の挙動に合わせ、コードからも削除した（挙動不変）。同じ日に、19路の concede_max_loss / siege_max_loss の誤記（4.5 / 6.0。コード・config・spec・マニュアルは 4.0 / 5.0）も直した。盤ごとに値を変えるなら盤別キーにする（`ai-settings-gui.md`「ai.py での設定読み取り」）。

| パラメータ | デフォルト値 | 備考 |
|---|---|---|
| siege_transition_move | 40 | 攻撃フェーズ移行の最小手数 |
| siege_min_group_size | 5 | ターゲット最小グループサイズ |
| concede_max_loss | 4.0 | 序盤の許容最大損失（目） |
| siege_max_loss | 5.0 | 攻撃時の許容最大損失（目） |
| siege_proximity_stddev | 3.0 | ターゲット近接重みの標準偏差 |
| siege_instability_min | 0.3 | ターゲット判定の最小不安定度 |
