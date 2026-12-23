# HumanStyle（9段ほか）の値

## 悪手フィルタ閾値

| パラメータ | 19路・13路 | 9路盤 |
|---|---|---|
| OPENING_THRESHOLD | 2.8 | 0.5 |
| NORMAL_THRESHOLD | 5.6 | 3.3 |

## 第一感ぶれ（全盤面）

| パラメータ | デフォルト値 | 備考 |
|---|---|---|
| first_impression_deviation | false | ONで第一感上位3位中のhumanPolicy≥5%かつ損失0.5〜上限目の手のうち最も損失の少ない手を確定選択（9路=1.5目、13路・19路=2.0目） |
| first_impression_deviation_opening | false | ON（+deviation ON）で序盤でも第一感ぶれを適用する（デフォルトOFF=序盤は無効） |
| first_impression_green_blend | false | ON（+deviation ON）で第一感1位が緑(loss<0.5)かつ非最善の場合、第一感1位と上位3位中の最小損失手(0.5〜上限)をgreen_ratioで選択 |
| green_blend_green_ratio | 0.5 | green_blend時の緑手選択確率（0.4=dev寄り40/60・0.5=均等50/50・0.6=緑寄り60/40） |

## 星打ち布石の強制（`force_star_opening` / `ai:human`）

| パラメータ | 既定 | 説明 |
|---|---|---|
| `force_star_opening` | false | true で序盤の星点を強制する（HumanStyle の**2連星**） |

実装は共有ヘルパー `_compute_star_opening_targets(board_size, stones, ai_player, n)`
（`ai.py`）。`n=2` が HumanStyle の2連星、`n=3` が Jigo の三連星
（`jigo_force_sanrensei`・19路専用）で、**同じヘルパーを共用**している。

`n=2` の挙動: 隅4星のみを使う。自分の星が0個なら空いている隅星（相手が星を打っていれば
その**対角**）、1個なら**同じ辺**の星、を目標にする。強制不要・完成済み・盤面非対応なら
空集合を返して通常選択に戻る。

**確認**: ログの `[HumanStyleStrategy] force_star_opening:` 行。

星打ち布石ロジックは `ai.py` の共有ヘルパー `_compute_star_opening_targets` に集約し HumanStyle の2連星と共用。
