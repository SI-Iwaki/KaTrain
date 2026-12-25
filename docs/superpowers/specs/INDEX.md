# spec 索引

設計と実測の一次記録。**サイズが大きいものは Read で全読みせず、Grep で該当節だけ引くこと**。

凡例: 🟢 実装済み ／ 📝 設計済み・実装待ち ／ ⛔ 棚上げ・未実装（コードに存在しない） ／ 📄 調査・解析のみ（実装を伴わない）

---

## AI 戦略（`katrain/core/ai.py`）

作業前に `.claude/rules/ai-core.md` と `docs/ai-reference/` の該当ファイルを読むこと。

### 力戦派（FightingStrategy）
| spec | |
|---|---|
| `2026-04-06-fighting-human-failsafe-design.md` | 🟢 human モードのフェイルセーフ |
| `2026-05-30-fighting-complexity-design.md` | 🟢 複雑化モード `complex`（切りボーナス＋損失予算ゲート） |
| `2026-05-31-fighting-complex-humble-design.md` | 🟢 `complex_humble`（GUI「力戦派（調整）」） |
| `2026-08-06-fighting-loss-threshold-gui-design.md` | 🟢 悪手フィルタ閾値の GUI 化（盤面サイズ別・フェーズ別） |

### 攻城（SiegeStrategy）・狩猟（HuntStrategy）・一致率低減（Divergence）

注: 攻城・狩猟の spec にある「13路」既定値の列は**一度も効いていない**（config.json が全キーを19路の値で持つため。2026-09-18 に確認し、コードから削除＝挙動不変）。現在値は `docs/ai-reference/` の `siege.md`・`hunt.md`。

| spec | |
|---|---|
| `2026-04-06-ai-diverge-mode-design.md` | 🟢 AI一致率低減モード |
| `2026-04-09-siege-strategy-design.md` | 🟢 攻城戦略 |
| `2026-04-10-siege-humanpolicy-design.md` | 🟢 攻城への humanPolicy 導入 |
| `2026-04-10-fighting-hunt-mode-design.md` | 🟢 狩猟モード |
| `2026-04-10-hunt-invasion-design.md` | 🟢 侵入フェーズ |
| `2026-04-10-hunt-invade-deviation-design.md` | 🟢 侵入フェーズの第一感ぶれ |
| `2026-04-11-hunt-attention-focus-design.md` | 🟢 注意フォーカス（2アンカーmax方式） |
| `2026-04-11-hunt-divergence-strategy-design.md` | 🟢 狩猟＋一致率低減 |
| `2026-04-12-hunt-semeai-pursuit-design.md` | 🟢 攻め合い追撃 |
| `2026-04-12-hunt-score-adaptive-design.md` | 🟢 スコア適応型の損失制御 |
| `2026-04-12-hunt-dead-stone-avoidance-design.md` | 🟢 死石回避 |

### 持碁（JigoStrategy / Jigo9Strategy）
| spec | |
|---|---|
| `2026-04-12-jigo-humanlike-design.md` | 🟢 人間らしさ改修 |
| `2026-04-13-jigo-weak-opponent-design.md` | 🟢 弱相手対応 |
| `2026-04-13-jigo-dynamic-rank-calibration-design.md` | 🟢 動的 rank 閾値校正 |
| `2026-04-13-jigo-large-lead-max-loss-design.md` | 🟢 圧勝時の `max_loss_per_move` 動的緩和 |
| `2026-04-19-jigo-epsilon-tiebreak-design.md` | 🟢 ε バンド tiebreak |
| `2026-05-16-jigo-deception-phase-design.md` | 🟢 油断誘発（deception）フェーズ |
| `2026-05-17-jigo-deception-13path-sliders-design.md` | 🟢 deception の13路スライダー化 |
| `2026-05-30-jigo-force-sanrensei-design.md` | 🟢 三連星強制オプション |
| `2026-06-04-jigo-9x9-dedicated-mode-design.md` | 🟢 持碁（9路）専用モード `ai:jigo9` |
| `2026-08-05-jigo-endgame-humanstyle-design.md` | 🟢 ヨセ段階の HumanStyle 9段委譲 |
| `2026-04-14-jigo-response-speedup-design.md` | 🟢 応答速度改善（案A） |
| `2026-04-14-jigo-stage2-default-analysis-design.md` | ⛔ **REJECT**（案C: Stage2 を既定解析で代替） |
| `2026-04-15-jigo-stage2-per-mode-clean-analysis-design.md` | ⛔ **REJECT**（フェーズ2 scoped・commit 114b654 で revert） |

### 9路・盤面サイズ専用
| spec | |
|---|---|
| `2026-08-06-parity9-strategy-design.md` | 🟢 一致率追随（9路）`ai:parity9` |
| `2026-08-10-enigma9-strategy-design.md` | 🟢 難解 `ai:enigma9` / `enigma13` / `enigma19`（追記2=13路・追記4=19路・追記5=持碁狙い・追記12〜12-3=難解＋ `enigma{9,13,19}plus`＝ΔE 床＋罠探索の拡張・13路実対局で E/手 1.37→1.97） |
| `2026-08-25-enigma-locality-design.md` | 🟢 難解 13/19路の局所性オプション（own_rare の局所化＋同点帯タイブレーク・実装済み・13路実測あり（推奨 σ3・既定 OFF）・19路未校正） |
| `2026-09-17-enigma-gamble-design.md` | 🟢 難解 / 難解＋の序盤の賭け罠オプション（窓の中で ΔE・応手の見つけにくさ・勝率フロアの資格がある罠を net 比較を飛ばして打つ・既定 OFF）。ログ 18 局の再集計で「応じ損ねたら優勢」の在庫はほぼゼロと確認したうえでの緩和版・**実戦校正は未実施** |
| `2026-09-18-enigma-overdraft-design.md` | 🟢 難解 / 難解＋の「捨て身の罠」オプション（勝勢の消費モードでリードの予算を超え、応じられたら最大 D 目の劣勢・引っかかれば勝勢のままの罠を net 比較を飛ばして打つ・既定 OFF）。13路 18 局の反実仮想で在庫あり（必ずマイナス・6 プローブで 0.8 回/局）と確認・期待値は毎回 −3〜4 目＝演出用・**実戦校正は未実施** |
| `2026-11-17-enigma-underdog-design.md` | 🟢 難解 / 難解＋の「劣勢演出の罠」オプション（序盤〜中盤の中ほどまでの窓の中で、リードしている手番に「応じられたら必ず少し劣勢・正しい応手は見つけにくい・ΔE 0.5 以上・引っかかれば 1 目以上のリード」の罠を、捨て身の罠の経路を再利用して打つ。消費モードでない小差のリードでも開く・1 手の損失は勝負手損失上限まで・既定 OFF）。実装を復元 SGF 18 局の 50 手までの全手番に掛けて 0.72 回/局（6 プローブ・9/18 局で 1 回以上）・1.44 回/局（12 プローブ）・期待値は毎回約 −3 目＝演出用・実際に劣勢になるのは数局に 1 回の見込み・**実戦校正は未実施** |
| `2026-12-17-enigma-natural-floor-design.md` | 🟢 難解 / 難解＋の「自然さの床」（最善手以外へ外す手に 9段 humanPolicy の下限を求める・プローブ後の判定＝解析条件不変・通常の外しと 3 種の罠の全経路に効く・既定 OFF）。原因は own_rare（hp が低いほど加点・下限なし）×勝勢の消費モード、罠の経路には hp の条件が無かった。19路 7 局で外しの 38% が hp < 0.5%・差し替えはほぼこの帯・その実現値は 1 手 −0.86 目。差し替え 10 局面の再現で 0.5% は不十分・1% で消える＝ユーザーローカル 19路＋は 1%・**実戦校正は未実施** |
| `2026-12-19-enigma-opening-deficit-design.md` | 🟢 難解＋13/19路の「序盤の劣勢」（`enigma{13,19}plus_opening_deficit_*`・既定 OFF）＝4〜49 手に 9段も打つ少し損な手をわざと選び、たまに 2〜5 目の劣勢の碁を作る。自己対局 24 対で 2 目以上の劣勢 2→10 局・最悪 −4.9 目・勝敗は両方 24 勝 0 敗。罠だけ・早い定石外しの案は劣勢になりにくく見送り。§6: 上限は 110 手・25 目まで広げられる（9段役のハンデ戦で 15 目 7-1・30 目 4-3-1）・19路の難解＋だけ劣勢でも罠を続ける。§7: 最初の実戦で劣勢が見えず、1 手の損の上限を 6→15 目にし、最善手が中くらいの罠でも損な手を優先する（損 3 目以上の手 4.9→9.3 回/局・劣勢の局の割合と一致率は 12 局ずつでは差が読めない）。§8: 窓の中で結局最善手を打つ手番を、受けにくさを落とさない自然な手へ替える（1 局 1〜2 回・窓の中の一致率は戻りを引いて 実戦 40→約 39%・自己対局 33→約 31%・その後の罠が減った証拠なし）。§9: 13路へ対応（1 手 8 目まで・窓 50 手・許す劣勢 10 目。24 対で 2 目以上の劣勢 1→11 局・一致率 49→44%・23 勝 1 敗）。⏸ §10: 19路で窓の後も 20 目以上リードの間は続ける案は計測済み・**保留（未実装）**＝最善手 −1.3〜−1.8 手/局、実装の手引きあり |
| `2026-12-20-enigma-floor-first-design.md` | 🟢 難解 / 難解＋の「自然さの床」（`enigma*_min_own_hp`）で落ちる手を、子局面を読んだ後でなく読む前に落とす＝選ぶ手は同じで着手だけ速い。同じ解析結果を渡した新旧の照合は実戦の棋譜の 272 局面・合成 6 万局面で差 0 件。19路の緑（明らか）の手番の着手決定 1.25 → 0.12 秒・監視の流れ全体 1.39 → 0.65 秒（中央値） |
| `2026-12-20-enigma-opening-fast-design.md` | 🟢 難解＋19路の「序盤を速く打つ」（`enigma19plus_opening_fast_moves`・既定 OFF）＝9段に任せる手番の最初の N 手だけ探索を減らし、減らした通常解析は AI の着手後にエンジンが空いたら元へ戻す。1 手 1.3〜1.7 → 0.2〜0.3 秒・損と差し替えと劣勢の頻度は同じ・最善手の一致は 1 局約 0.5 手増える見込み |
| `2026-12-21-enigma-report-lowering-design.md` | 🟢 難解＋13/19路の「終局レポート引き下げ」（`enigma{13,19}plus_target_accuracy` / `_surplus_trap_max_loss` / `_forced_hp_guard`・既定 OFF・**Gemini が実装**）の計測記録。3 キーのどれか 1 つで約 8 つの変更の束がまとめて ON（9段候補の注入・最善手への加点の停止・差し替えの出口など）。実戦の同じ局面の OFF/ON 比較で最善手一致率 19路 36.6→29.3%（局平均 −6.9pt [−9.0, −4.7]・9 局 885 手番）・13路 40.9→35.9%（−4.8pt [−6.3, −3.1]・11 局 577 手番）、相手の期待損失 E は落ちない。効くのは 19路 110 手以降・13路 50 手以降でリード 6 目以上。19路は束だけで −5.4pt、13路は target と surplus も要る。手が変わった後の展開と勝敗は未計測 |
| `2026-12-21-enigma-plus-v2-core-logic-design.md` | 🟢 難解＋13/19路「第2世代コアロジック刷新」実装設計書（擬装自然度スコア・`underdog` 優先と難解 `deficit`・余剰リード連続消費・罠破壊ゼロ化・先読み完全同期）。コード／既存テスト照合レビュー済み。GUI設定キー新設なし・既存 `_report_lowering_active()` ON 時のみ有効で既定 OFF はビット同一。段階的実装プラン `plans/2026-12-21-enigma-plus-v2-core-logic.md`（Task 1〜5）あり。**Task 1（罠破壊ゼロ化＋余剰リードの解放）は 2026-12-21 実装済み**（§7）：同じ局面の比較で、13路は一致率 +1.4〜3.2pt（罠を壊す差し替えが最善手に戻るぶん。劣勢演出 50 手と組むと束の下げ幅は −0.8pt まで縮む）、19路は一致率 +1.2pt［0 をまたぐ］・正確度 −3.5・E +0.10。13路は同日にクラス属性 `TRAP_KEEP` で条件を緩めた（要求 E <= 1.25・受けやすい手は禁止のまま）。劣勢演出 50 手で、束の下げ幅は −0.8pt → −4.4pt に戻った（主に 50 手まで）。E は全体で保ったが、50 手からは下がった。勝敗は未計測。**Task 2（擬装自然度＋reply_rare の減衰＋罠の輪）も同日実装**（§8）：実戦ログの Score 行でのオフライン検算で、通常の外しの own_hp < 5% が 19路 37.5→27.6%・13路 56.9→38.2%、E は横ばい、ユーザーが差し替えた外しは 19路 6/6・13路 19/24 を打たなくなる。実戦の同じ局面の再計測では、19路は外しの own_hp < 5% が 48→35%・E は横ばい、ただし一致率 +2.4pt [+0.7, +4.4]（束の下げ幅 −5.8→−3.2pt）。13路（劣勢演出 50 手）は自然さも一致率も揺れの内で変わらない。19路の「罠を壊さない」条件にも天井（0.6 × min(best_E, 3.0)・受けやすい手の禁止）を入れた。Task 3（underdog 優先・難解度重み付きの序盤の劣勢・確定廃棄プローブの削減）実装済み: オフラインで find >= 0.7 の手と罠を壊す手が 0、打つ手番は 19路 60→49・13路 144→107。実戦の同じ局面の再計測では、劣勢演出の罠が 19路 1→7・13路 4→15 回に増え、序盤の劣勢の受けやすい手（find >= 0.5）は 41→3・49→3 に減った。on 同士の一致率は揺れの内（19路 −0.1pt・13路 +0.7pt）。2 本目の off 腕と比べた束の効果は、13路 −4.0→−2.8pt・19路 −4.3→−5.4pt。窓の中では序盤の劣勢が減って最善手が戻る。劣勢演出の罠には、束 ON のときだけ hp 1% の床と自然さの加点を入れた（13路は 15 手中 7 手が hp 0.1〜0.4% だった）。Task 4（先読みの呼び忘れ 3 か所＋束 ON の wave2 で親 humanSL・注入 9段候補を温める）実装済み。**Task 5（計測・§11）**: 13路の実戦の同じ局面（劣勢演出 50 手・最終版）で、劣勢演出の罠の hp < 1% は 7→0、束の効果は局ごと平均で −2.6→−1.3pt［0 をまたぐ］（全手番をまとめると −2.8→−1.2pt）、E/手番は保った。19路は Task 3 の記録を最終とする。13路の自己対局 24 対（第2世代の前 `40f65eac` → 最終版）では、次のとおり。勝敗 21-2-1→24-0、相手の実損失/手 1.34→1.36、game_report の一致率 37.6→39.6%［+2.0・0 をまたぐ］、正確度 70.4→69.5。50 手までに 5 目以上の劣勢に入った局は 13→8（序盤の劣勢の手が 284→183 回）。盤面監視の着手時間（19路）は、手番の構成を揃えた平均で 1.13→0.97 秒（生の中央値 0.99→0.73 秒には構成の違いが混ざる）。速くなったのは最善手の手番（0.68→0.37 秒）と序盤の劣勢の直後の手番（root 0.65→0.36 秒）。難解（赤）の手番は速くなったと言えない（p90 2.09→2.90 秒）。判定基準は ①（緩めた TRAP_KEEP で）・②・⑤ を満たし、③ は 19路だけ、④（一致率を下げる）は未達 |
| `2026-12-21-enigma-plus-v3-competitive-lowering-design.md` | 🟢 難解＋13/19路「第3世代：接戦維持・準一本道解放・ヨセ余剰消費」実装設計書（勝率 6〜7割許容への前提転換・`underdog`/`opening_deficit` のヨセ前延長と延長区間ブレーキ・低確保ラインと余剰難解消費分岐 `1b`・`forced_hp_guard` 95% と `semi_forced` 緩和・13路ローカル設定ギャップ解消）。新規 GUI キー 0 個・束 ON 時のみ有効で既定 OFF はビット同一。**Task A〜C 実装・計測済み（2026-12-21・§6）**: 13路の自己対局 24 対で勝敗 24-0→15-9、一致率 39.6→31.5%、正確度 69.5→56.9、相手の実損失は変わらず（目標の 30% 前後・55 以下にはわずかに届かず）。負けた局は序盤に劣勢へ入ったまま罠の損を重ねていた。19路は同じ局面の比較で ON 腕 26.1% / 37.5（目標達成・下げの大半は大差の手番）、自己対局 12 局 7 勝 5 敗（58%・95% 区間 [32, 81]）・一致率 28.9%・正確度 52.2＝負けた 5 局のうち 3 局は 110 手でリードしていた碁を延長した序盤の劣勢と劣勢演出の罠が削った形（正確度が目標 45 に届かず延長が切れない）。受けやすい手は合計で維持、劣勢演出の罠の hp<1% は 0。§6.9 切り分け（2026-12-22・13路・同じ seed 24 局ずつ）: 前の版 24-0・39.6%・69.5 → 第3世代のコード×旧設定 21-3・36.8%・62.9 → 第3世代の設定で max_loss だけ 1.5 18-6・34.2%・65.8 → 第3世代 15-9・31.5%・56.9。勝率と一致率は 3 段とも同じ向きに下がる（一致率はどの段も −2.7pt 前後）が、24 局では段ごとの差はどれも 0 をまたぎ、負けの配分は決まらない（有意なのは 3 段の合計だけ）。正確度はコード −6.6・max_loss −8.9 が効き、max_loss 以外の設定は +2.9（0 をまたぐ）。max_loss 6 の印は劣勢 −2 目未満の手番の罠の損（24 局で 44→461 目）、max_loss 以外の設定の印は劣勢の手番の倍増（213→415）。**§7 仕上げパッチ（2026-12-22・束 ON のみ・OFF ビット同一）**: 延長区間の序盤の劣勢の止め所をリード +1.5 目に（応じられた後もリード 0 以上）・大劣勢（13路 −6／19路 −8 目以下）の罠の cap を 3／4 目に。13路 24 局で 20-4（5段 11-1・9段 9-3）・一致率 35.0%・正確度 63.3＝自滅大敗は消えた（負けの最大 −29.8→−15.8 目）が、勝率は 6〜7 割を超え、正確度 +6.4（有意）で下げ幅は保てなかった（未達）。19路はパッチ後未計測。**ユーザーの決定でコードは第3世代に戻した（§7.9）** |
| `2026-12-22-enigma9-v3-design.md` | 🟢 難解＋9路の終局レポート引き下げ（推奨 50／6／90%・既定 OFF）。研究外しの検証（公開棋譜）・2500 相当の計測相手・未確定点によるヨセ判定・選んだ手の読み直し・最善手の手前の出口。60 局で一致率 64.8→50.9%・正確度 73.1→72.6・50 勝 2 敗 8 分。§8 自然さの下限案・§9 外部 AI の 4 案は不採用（壁はリードの不足） |
| `2026-12-23-enigma9-speed-design.md` | 🟢 難解＋9路の着手を速くする（読む量と選び方は同じ）: 9路専用の戦略のときだけ KataGo の NN バッファを 9×9 にして裏で切り替える（同じ読みが約 3 倍速い。13路専用の戦略は 13×13 で着手が約半分の時間＝§10。黒番の初手は対局を待つ間に準備しておく＝§12〜§14）・先読みは読み直しの後に 1 回だけ始める・先読みの対象を広げる。値の一致・同じ解析結果での新旧照合・着手時間の計測つき |
| `2026-12-23-enigma13-target-2850-design.md` | 🟢 難解＋13路を囲碁クエスト 2850 相当に勝率 7〜8 割へ: 検証役の作り方・6 つの組の比較（採用案は `max_loss` 3・劣勢演出 OFF・77%）・負けているヨセの損の上限 `enigma13plus_yose_behind_max_loss`（既定 OFF）。実対局は未確認 |
| `2026-12-23-enigma9-consult-brief.md` / `2026-12-23-enigma9-consult-response.md` | 📄 難解＋9路の外部 AI への相談文と回答（事前確認の結果は上の spec の §9） |
| `2026-12-17-enigma-best-reduction-design.md` | 🟢 難解＋の最善手を減らす 2 オプション（点差の許容 `near_margin`＝受けが易しくならない手へ替える・接戦の損の重み `close_cost_weight`。どちらも既定 OFF）。最善手を打った理由のログ内訳（13路 9 局・19路 5 局）と自己対局 13路の比較。§7 は自然な手への差し替え 3 種（`opening/mid/yose_natural_loss`・2026-12-18・既定 OFF）＝序盤は 1 局 −1.6〜−1.8 手で確か、中盤は 1 回 −0.8 手と引き換えに直後の罠が減る、ヨセはほぼ不発。§8 は勝勢の差し替え（`winning_natural_lead/loss`・2026-12-19・最善手が罠でも自然な手へ・1 回 −0.93 手）。§9 は 19路（10 目・損 2 目・序盤 1.0 をローカルで ON・実戦 34 場面の 2 分岐で 1 回 −1.26 手・罠は減らず・自己対局 8 局と本体で動作確認） |
| `2026-09-17-mimic13-strategy-design.md` | 🟢 擬態（13路）`ai:mimic13`＝相手より低い一致率で勝つ。price = vloss − ΔE をリード連動の λ で買う・自然さ（humanPolicy）か罠（ΔE）の資格・ヨセは 9段委譲・**実戦校正は未実施** |
| `2026-09-23-veil-strategy-design.md` | 🟢 韜晦（9/13/19路・画面の名前は 2026-09-25 から「一致率ひかえめ」）`ai:veil9` / `veil13` / `veil19`＝勝ち優先で自分の一致率を絶対目標（13路 30%）まで下げる。同値外しは常に・支払う外しと明らかな一手の外しは一致率が目標超のときだけリード余剰から・外しは子局面で検証し（決着局面の即決は best と候補の2手だけプローブ〈2026-09-25〉・終局帯の手は通常の解析で決める）最安帯の hp 最大・ヨセは委譲しない・ponder なし・罠は A/B 用スイッチ・失着の層（§13・2026-09-25・既定 OFF・LOG／ON。計画 `plans/2026-09-24-veil-blunder.md`）。ハーネス（`calibration-data/selfplay/veil13-campaign.md`）の実測は自分の一致率 spec の初期値 3 run 平均 51.5%・loose 45.2%＝目標に届かず・下限は構造的（段階1で最善手を打つしかない手番 52.7%）・**13路の既定は 2026-09-25 のユーザーの決定で段階1b の loose**（安全条件は据え置き）・接戦ストレス（AI 不利 4 目・HumanStyle 9段・20 対）で勝ちの安全は初期値・loose とも可（どちらも 20-0・難解＋は 17-2-1 / 19-1。攻めプリセットは未測定）・19路は未校正・9路はハーネスで計測済み（§16.6・コードの既定は据え置き・ユーザーのローカル設定は 9路 layers／13路は 2026-10-11 に研究外し OFF・2026-11-12 から 9/13/19路とも同値外しを広げた設定〈free_wr_drop 5%・free_loss 0.5〉）・**実戦校正は未実施**・§14 最善手しか無い手番の外し（2026-09-25・既定 OFF）・§15 序盤の研究外し（2026-09-26・実装済み・既定 OFF・窓の中は難解＋に任せる）・§16 9路の校正と研究外しの計測（2026-09-26・結果 calibration-data/selfplay/veil9-campaign.md） |
| `2026-11-11-veil-opening-parity-design.md` | 📝 一致率ひかえめの序盤の互角外し（相手の一致率を基準に、序盤の同値外しの関門を広げる層）＝**設計のみ・未実装**。13路の自己対局（強い相手 O2＝humanSL 9d τ0.3・0.5目超の手なし／ミスもする O7・O3）で、研究外し ON は強い相手に逆効果（自分の一致率は下がらずリードを失う・9段委譲 11→4 も同じ）、同値外しを広げる（free_wr_drop 5%・free_loss 0.5）はミスもする相手に 40-0 のまま序盤か局全体を下げる（ほぼ間違えない相手には勝ちが減る）。相手並み（44〜48%）に届かない律速は予算ではなく在庫（9段らしい代替手が無い手番）。ユーザーの決定でユーザーの設定（9/13/19路）に同値外しの拡大を入れて終了（測ったのは 13路だけ） |
| `2026-05-23-maze-strategy-9x9-design.md` | ⛔ **未実装**（`MazeStrategy` はコードに無い） |
| `2026-05-24-ko-strategy-design.md` | ⛔ **未実装**（`KoStrategy` はコードに無い） |

⛔ の2本が棚上げになった理由は memory `project_per_move_planning_wall.md`（多手先計画が要る結果は
1手ごとの重み付けでは強要できない、という構造的な壁）。

### 評価・デバッグ基盤
| spec | |
|---|---|
| `2026-04-11-strategy-debug-cli-design.md` | 🟢 戦略デバッグCLI（`katrain_debug`） |
| `2026-09-23-selfplay-harness-design.md` | 🟢 自己対局ハーネス `katrain_debug.selfplay`＝戦略 vs humanSL ボット（実戦の相手に校正）を無人で N 局打たせ、本物の `game_report` で両者の一致率・勝敗・目差を集計。seed 対の ABBA・接戦ストレス層・投了なし・影判定・hp 監査。実装 `katrain_debug/selfplay*.py`・データ `calibration-data/selfplay/`（相手ボットは校正済み: rank_1k / rank_1d / rank_3d・τ 1.0・投了は length モデル（手数中央値 81 vs 実戦 78.5・AI 側のずれ -0.8pt）・結果 `selfplay/selfplay-calibration-results-20260924-length.md`） |
| `2026-04-14-lambdago-cheat-metrics-design.md` | 🟢 `--batch` のチート検出メトリック |

---

## 詰碁

作業前に `.claude/rules/tsumego.md`（設計と落とし穴）と `.claude/rules/tsumego-parameters.md`（パラメータ値）を読むこと。

### キャプチャ・盤面認識・出題
| spec | |
|---|---|
| `2026-07-28-tsumego-capture-design.md` | 🟢 画面キャプチャ→KaTrain自動反映 |
| `2026-07-29-tsumego-auto-ai-black-design.md` | 🟢 黒番AI自動着手 |
| `2026-07-29-tsumego-core-region-design.md` | 🟢 コアクラスタ検出とリージョン保証 |
| `2026-07-29-tsumego-frameless-design.md` | 🟢 枠なしモード |
| `2026-08-13-tsumego-web-capture-design.md` | 🟢 Web詰碁（格子線＋座標ラベルOCR） |

### 着手選択・死活ソルバ・回答帳
| spec | |
|---|---|
| `2026-07-29-tsumego-ownership-design.md` | 🟢 **199KB**・`ai:tsumego` の着手選択。case A〜AG の一次記録 |
| `2026-08-01-tsumego-solver-design.md` | 🟢 **150KB**・死活ソルバ（Rust df-pn） |
| `2026-08-02-tsumego-answer-book-design.md` | 🟢 回答帳（誤答問題の手動記録と対称一致再生） |

### 速度（いずれも精度不変）
| spec | |
|---|---|
| `2026-07-31-tsumego-analysis-speedup-design.md` | 🟢 並列発行・先読み |
| `2026-08-03-tsumego-latency-overlap-design.md` | 🟢 手番内投機（段階1+2） |
| `2026-08-03-tsumego-stage3-early-speculation-design.md` | 🟢 root 部分結果からの前倒し投機（段階3） |
| `2026-08-23-tsumego-capture-latency-growth.md` | 🟢 自動ループで 1 問ごとにキャプチャ反映が +12〜16ms 伸びる問題（`CollapsablePanel` のタブ作り直し × Kivy `bind()` の O(observer 数)）。GUI パイプラインのプローブ `calibration-data/tsumego/capture_loop_latency_probe.py` |

### 誤答の調査・修正
| spec | |
|---|---|
| `2026-08-09-tsumego-answer-book-replay-design.md` | 🟢 回答帳リプレイ検証基盤 |
| `2026-08-13-tsumego-answer-book-fixes.md` | 🟢 フルリプレイ（501手順）による外科的修正4件 |
| `2026-08-10-tsumego-ambiguity-analysis.md` | 📄 「候補の曖昧さ」による誤答トリアージ（494件）。**却下した施策も数値つきで記録** |
| `2026-08-15-tsumego-followup-hypothesis.md` | 📄 リプレイ 20260815（538手順）と follow-up 収束仮説の検証 |
| `2026-08-15-tsumego-extraction-expansion-design.md` | 📄 **53KB**・抽出器拡張。§0/§0.7 が結論（A も B も net≈0 で打ち止め） |
| `2026-08-15-tsumego-extraction-expansion-handoff.md` | 📄 同上の引き継ぎ文書 |

---

## 盤面監視

| spec | |
|---|---|
| `2026-08-18-board-watch-design.md` | 🟢 **97KB**・`board_watch.py`。対局アプリの着手を検出して人間側の手として片方向注入（トグル `ctrl+alt+d`）。追記10 で連続対局（対局者アイコンから KaTrain の AI の色を自動判定・次の対局で監視を自動で張り直す）、追記11 で輪の色を局面の難しさ（明らか／普通／難解・humanSL 9段の先回り）で塗り分け、追記15 で複数の候補（最善手・第一感・人間らしい手・罠かどうか）を輪＋字で表示し、表示した候補をアプリで打ったら決定手を差し替え、追記19 で開始待ち（盤が出る前に開始しても、出たら自動で監視を始める）、追記17 で野狐囲碁のスマホ版の自分の色（左のアバターの角の石）を読んで連続対局に対応 |
| `2026-08-22-tsumego-white-auto-apply-design.md` | 🟢 `board_watch.py` + `__main__.py`。詰碁モードでアプリの白の応手を自動反映（影グリッド方式・`reconcile` は無変更） |
| `2026-08-23-tsumego-autoloop-design.md` | 🟢 実装済み。詰碁の自動ループ（ADB でアプリを操作し 出題→回答→正誤→誤答なら ヒント歩きで回答帳へ自動収穫→次の問題）。前提実測（ADB 疎通・役割推定誤り 3.7%・再出題率）と台帳 `tsumego_ledger.jsonl` |
| `2026-11-15-spectate-watch-design.md` | 🟢 実装済み。観戦モード（トグル `ctrl+alt+w`）: 黒白とも画面から来る対局を取り込んで分析するだけ。`board_spectate.py` / `screen_ocr.py`。野狐は窓タイトルと文字認識でルール・コミ・アゲハマを読む。アゲハマのコミ換算は KataGo で検証済み（§5.4） |
| `2026-12-22-compact-window-design.md` | 🟢 実装済み（実対局の指摘を 2026-12-23 に修正・修正後の実対局は未確認）。小窓（`ctrl+alt+s`・`--compact` 起動）: KaTrain の窓を「グラフ＋レポート」か「盤」だけの小さい表示に切り替え、対局アプリの横へ自動配置。2026-12-24 にルールとコミの行（§7・野狐のコミの調査も）。`compact_window.py` / `compact_view.py` / `compact_panel.py`。続きは重ね描き（次の行） |
| `2026-12-22-board-overlay-design.md` | 🟢 実装済み（既定 OFF・実対局は未確認）。重ね描き（`ctrl+alt+e`）: 対局アプリの盤の真上に、地の見込み・死にそうな石・候補手の損失を描く。2026-12-24 に描き方を薄くし、種類ごとの ON/OFF にした（§6）。アプリに出ている盤と一致する局面だけを描く。`board_overlay.py` / `overlay_view.py` |
| `2026-12-25-move-classification-design.md` | 📝 レビュー済み・Phase 0 は済み・未実装（R1 を 13路と 19路に入れるかの了承待ち）。輪の色を「速着手（緑）・長考手（赤）」に作り直す（主な対象は難解＋19路・問い合わせは足さない）。研究手（青）は実戦で 1 局 0.4〜0.6 手しか無く見送り。下調べは `calibration-data/board-watch/ring3/`、計画は `../plans/2026-12-25-move-classification-phase0.md` |

---

## 開発環境

| spec | |
|---|---|
| `2026-04-19-ccmux-introduction-design.md` | 📄 ccmux 導入検討（KaTrain のコードには無関係） |

---

---

## ドキュメント

| spec | |
|---|---|
| `2026-08-29-user-manual-design.md` | 🟢 利用者向け完全マニュアル（`docs/manual/index.html`・スクショ自動撮影 `tools/manual_screenshots.py`） |

---

## 実装プラン（`docs/superpowers/plans/`）

57本。上の各 spec と**1対1で対応する実装チェックリスト**（ファイル名は spec から `-design` を
除いたもの、例 `2026-08-18-board-watch.md` ↔ `2026-08-18-board-watch-design.md`）。
実装済みの機能では履歴的な資料で、**現在の挙動を知りたいなら spec か rules を見ること**
（プランは着手前に書かれるので、実装中に変わった判断が反映されていない）。
`2026-09-24-veil-blunder.md` は独立の spec を持たない追加の計画（韜晦の spec `2026-09-23-veil-strategy-design.md` の §13 失着オプション。13路の既定を loose にする変更と決着局面の即決の検証も含む）。`2026-09-25-veil-forced.md`（同 §14 最善手しか無い手番の外し）と `2026-09-26-veil-opening.md`（同 §15 序盤の研究外し）と `2026-09-26-selfplay-9x9.md`（同 §16 9路の校正と研究外しの計測・ハーネスの 9路対応）も同じ spec の追加の計画。`2026-12-21-enigma-plus-v2-core-logic.md` は難解＋13/19路「第2世代コアロジック刷新」（`2026-12-21-enigma-plus-v2-core-logic-design.md`）の 5 段階実装プラン（Task 1〜5）。

---

## 校正・ベースラインデータ

`calibration-data/<機能名>/` に機能別で格納。命名規則は `<モード>-vs-<相手>-<YYYYMMDD>[-<色>].sgf`、
結果は `<機能>-results-<YYYYMMDD>.md`。既存 SGF は `clean_sgf_main_line.py` で main-line 化してから使う。

- `tsumego/` — E2E スイート（`e2e_suite.py` / `generate_move_e2e.py` / `solver_p1_suite.py`）とケース表
- `tsumego-web/` — Web キャプチャの実スクショ回帰（`validate_web_capture.py`）
- `jigo-speedup/` `jigo-endgame/` `parity9/` `enigma9/` `board-watch/` `runs/` — 各機能の校正結果
- `enigma-overdraft/` — 難解「捨て身の罠」の在庫の反実仮想（ハーネス `overdraft_cf.py`・集計 `overdraft_cf_report.py`・復元 SGF 18 局）
- `enigma-underdog/` — 難解「劣勢演出の罠」の設計前の実測（実戦ログ 18 局の窓の中の形勢 `window_log_inventory.py`・捨て身の罠の反実仮想データの再集計 `underdog_cf_reslice.py`・実装そのものの発動回数 `underdog_batch_fire.py`・結果 `enigma-underdog-results-20261117.md`）
- `enigma-natural-floor/` — 難解の自然さの床（実戦ログの判断分解 `parse_enigma.py`・hp 帯の差し替え `hp_buckets.py`・実現値 `realized.py`・後段適用の反実仮想 `cf_floor.py` / 損失上限の掛け直し `cf_settings.py`・差し替え 10 局面の katrain_debug 再現 `run_swaps.sh` / `sum_swaps.py`・19路 2 局の復元 SGF `recon19/`・分解済みデータ `e19.json` / `e13.json`・床 1% の最初の実戦の比較と床なし打ち直し `after-1pct/`）
- `enigma-best-reduction/` — 難解＋の最善手を減らすオプション: 中盤の自然な手への差し替えの副作用を同じ局面の 2 分岐で測る `natural_branch_cf.py`（KataGo 起動・結果 `natural-branch-20261218.*`。`--winning` で勝勢の差し替え用・結果 `winning-branch-20261219.*`。`--size 19 --recon` は実戦の復元棋譜 `recon19/` から・結果 `winning-branch-19-20261219.*`）・19路の序盤の在庫 `opening_stock_19.py`（KataGo 起動・結果 `opening-stock-19-20261219.txt`）・実戦ログだけで設定ごとに替わる手番を数える `winning_stock.py`・序盤の歯止めの確認 `opening_guard_replay.py`（KataGo 起動）・10 目以上の勝勢で替えられる手番の在庫 `big_lead_stock.py`（ログだけ）・ 最善手の理由の内訳 `best_reasons.py`・第一感が最善手でなかった手番の理由 `instinct_why.py`（どちらも実戦ログだけ・KataGo 不要）・接戦の損の重みが同じ局面で判断を変えたかの再計算 `price_cf.py`・最善手で終えた手番の seed ごとの対の差 `best_turns_paired.py`（どちらも自己対局の戦略ログから）・プールが空の手番でどの条件が効いたかと勝率⇔リード表 `pool_empty_why.py`（ログ＋棋譜の KT）・大差時の上限を上げたときの上限見積もり `largecap_cf.py`・第一感と最善手の罠の質 `instinct_quality.py`（実戦ログ）・罠の質を落とさずに替えられる手番の在庫 `free_stock.py`
- `enigma-opening-deficit/` — 難解＋13/19路の「序盤の劣勢」（13路は名前に `-13-` の付くファイル・`--size 13`・自己対局のログから差し替えの手番を抜く `deficit_swap_from_logs.py`）: 設計前の計測と試作（`proto_selfplay.py`・自然な損の手の在庫 `natural_frontier_19.py`・規則の比較 `frontier_rules.py`）、実装後の A/B 24 対の全文 `deficit-ab-20261219.txt`（集計 `deficit_report.py`＝50 手まで・`deficit_outcome.py`＝終局まで）・見本棋譜 2 局、上限を広げる計測の全文 `deficit-depth-20261219.txt`（走らせ方 `depth_selfplay.py`・集計 `deficit_depth.py`）、選び方の変更の計測 `deficit-rule-20261219.txt`（実戦 7 局の段位別の在庫 `natural_frontier_ranks_19.py` → `natural-frontier-ranks-19-20261219.json`・規則の見込み `rank_rules.py`・自己対局 `rule_selfplay.py`・集計 `rule_compare.py`）・最善手の差し替え（spec §8）の回数 `deficit_swap_stock.py`（→ `deficit-swap-stock-*-20261220.json`）と 2 分岐 `deficit_swap_branch.py`（→ `deficit-swap-branch-20261220.*`）・結果 `enigma-opening-deficit-results-20261219.md`。窓の後も続ける案（spec §10・保留）: ログから棋譜を復元 `extend_logs_to_sgf.py`・同じ局面での比較 `extend_stock.py`・棋譜 `extend-sgf-{13,19}/`・結果 `extend-stock-{13,19}-20261220.{json,txt}`
- `enigma-floor-first/` — 難解の自然さの床を読む前に掛ける変更: 新旧の `ai.py` の照合（合成局面 `synthetic_equiv.py`・実戦局面へ同じ解析結果を渡す `replay_equiv.py`）・対局と同じ流れの着手時間 `watch_flow.py`・実戦ログの時間の内訳 `turn_breakdown.py` と 2026-12-20 の結果
- `enigma13-target-2850/` — 難解＋13路の 2850 相当への調整: 棋譜からの検証役の較正（`fit13.py`・`report13.py`・`resign13.py`）・自己対局の条件（`run.sh`・`round4〜6.sh`）・集計（`metrics13.py`・`traps.py`・`yose.py`・`leak.py`）。棋譜は git 管理外の `experiments/selfplay/e13q/quest/`
- `enigma9-speed/` — 難解＋9路の着手を速くする変更: NN バッファの速度と値の一致（`nnbuf_*.py`）・同じ解析結果を渡す新旧照合 `equiv9.py`・対局と同じ流れの着手時間 `flow9.py`・切り替えの実機確認 `swap_real.py`・小窓の開始待ちから初手まで `gui_first9.py`（どれも KataGo 起動）と 2026-12-23 の結果
- `enigma13-speed/` — 上を 13路へ広げたときの計測: 値の一致 `value13.py`・決めた手 `decide13.py`・着手時間 `flow13.py`・19/13/9 の切り替え `swap13.py`・GUI `gui_smoke13.py`
- `enigma-opening-fast/` — 難解＋19路の「序盤を速く打つ」: 対局と同じ流れの着手時間 `opening_fast_flow.py`・探索数ごとの手の確率分布 `opening_fast_dist.py`（どちらも KataGo 起動）と 2026-12-20 の結果
- `enigma-report-lowering/` — 難解＋13/19路の「終局レポート引き下げ」: 実戦の同じ局面で 4 腕（off / off2 / lite / on）を比べる `report_lowering_stock.py`（KataGo 起動）・集計 `report_lowering_agg.py`・結果 `report-lowering-{19,13}-20261221.{json,txt}`（19路は `-smoke-` / `19a` / `19b` の 3 ファイルで 9 局）・復元棋譜 `sgf19/` `sgf13/`
- `enigma-fill/` — ⛔ **見送り**（2026-11-20）「終局時に空点がほぼ無い碁」にできるかの設計前計測（2026-11-19）: 難解＋／力戦派 complex／狩猟／攻めを解放した狩猟の 4 アーム × 24 局・投了なし。力戦派・狩猟のほうが終局時の空点は約 15 点多く相手の損失は 0.3 目/手少ない＝融合・乗り換えを支持する結果なし。攻めを解放した狩猟（対象 3 子・不安定度 0.2・追撃 ON＝Hunt フェーズ 14% → 33%）を足しても現設定の狩猟との差はノイズ内。2026-11-20 に目的を「両者が簡明に地を取れない状態を保つ（大差・大石を殺すのは可）」と確認し、地が固まる遅さ（ownership）で採点し直しても、難解＋より遅らせるアームは無し。実戦 742 手番の候補の在庫を数えると、損も罠も失わずに狙いへ寄せられる手は誤差を超えるぶんが 1 局に 0.5 回以下（⛔ 見送り＝2026-11-20 のユーザーの決定。難解＋は今のまま）、罠の買い増しは交換比 0.4〜0.6。実戦 20 局の並べ替えページ `realgames-compare.html`・解析 `ownership_trace.py` / `trace_report.py` / `build_compare_page.py`。結果 `enigma-fill-results-20261119.md`・集計 `fill_report.py` / `lead_trajectory.py` / `pool_double_pass.py`
- `enigma-relax/` — ⛔ **見送り**（2026-11-17）難解＋の余裕外し（大差の勝勢で最善手を自然な手へ外して一致率を下げる案。直後の数手番の罠が減るので本体から外した）: 結果 `enigma-relax-results-20261116.md`・実装の差分 `relax-implementation-20261116.patch`・判定の純関数 `relax_pick.py`・ログ反実仮想（`log_turns.py`・`relax_cf.py`）・自己対局 A/B の集計（`relax_ab_report.py`・`relax_ab_split.py`）・同じ局面の 2 分岐の反実仮想（`relax_branch_cf.py`）
- `selfplay/` — 自己対局ハーネス（`python -m katrain_debug.selfplay`）: 実戦 13路 18局の復元 SGF と事後 2500v レポート（`recon/`）・校正目標 `calib_targets.py`・相手ボットのプール `opponent_pool_13.json`（calibrate の出力）・試作と計測・韜晦の反実仮想・9路（`recon_9/`・`window_stats.py`・調査の集計 `enigma9_log_stats.py` / `opp_bot_match9.py`・韜晦 spec §16）（`README.md` に一覧）
