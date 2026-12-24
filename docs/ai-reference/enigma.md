# 難解・難解＋（今の動作と値）

今のコードの動き・値・守ること。実測の数字・経緯・見送った案は `enigma-history.md`（同じ見出しで引ける）。
全部は読まず、見出しを Grep（`^#`）して要る節だけ読む。計測の手順は `/enigma-measure`。

## 全体像（9路・13路・19路の難解）

さらに**9路専用の独立戦略 `ai:enigma9`（難解（9路））**を追加（2026-08-10・spec `2026-08-10-enigma9-strategy-design.md`。序盤〜中盤は損失上限 `enigma9_max_loss`〈候補値の天井1.8目＝**2目以上の損失手は打たない**〉と着手後勝率フロア `enigma9_min_winrate` の内側で「**相手が正しく応じることが最も難しい手**」へ積極的に外し、相手の研究した定跡・手筋を無効化する。難解さは候補ごとに子局面をプローブ〈クリーン500visits + humanSL 9段 humanPolicy 8visits・全並列発行〉して `net = E〈9段の応手分布で重みづけた相手の期待損失〉+ 十分な応手〈損失0.3以下〉の見つけにくさ + 自手の意外さ − 検証済み損失`（自手の意外さは応手が自明な手〈find_hp > 0.85〉で線形減衰＝E≈0 なのに自手の珍しさだけで目を払う手を塞ぐ・spec 追記11・2026-09-01） で測り、最善手も同じ尺度でスコアして `enigma9_net_margin`〈既定0〉以上勝る挑戦者だけ外す。**候補プールは visits>=1 まで広げ、採否の損失・勝率は子局面プローブの検証値で確定する**〈9路の通常解析は visits が1〜3手に集中し visits>=10 のプールは0〜1手に痩せる＝実測 move 8 で74手中2手。浅い候補の生 loss は打つ側に楽観的なので「生loss>cap」の足切りは安全側、偽に安い1visitの蜃気楼は検証capが落とす＝実測 生0.15→検証0.29。**1visitの生lossが悲観側に壊れて足切りされる手だけは救えない**＝既知の限界〉。攻め合い1手差の積極形成は専用検出なし＝相手の並みの応手が大損する局面は E が構造的に高く出て、安全ゲート〈cap+勝率フロア、どちらも相手最善応手込みの探索値〉が「間違えなければ勝てる場合のみ」を担保。**勝勢時はヨセ前に限り消費モード**〈`enigma9_large_lead_max_loss` 既定5.0・`enigma9_spending_plan`〉＝budget = lead−target が max_loss を超える間、cap をこの値まで緩和し **net の損失項を cost_weight = max_loss/budget に割引**する（cap を広げるだけでは E 典型0.2〜2目の中で3〜5目の勝負手が net で必ず負けて帯が使われない。初戦実戦ログ game_20260810_193156〈AI白番＝depth奇数〉でリード+6〜+38 の中盤後半が cap 固定のため admissible=0 連続＝強制最善手になり「一致率が異常に高い」というユーザー報告が起点。budget→max_loss で cost_weight は連続的に1へ戻り、毎手消費で lead は target+max_loss 近傍へ収束＝2目差勝ちへ余剰を難解さに変換。実測: 復元SGF move 21〈lead+12.6〉で admissible 1→15・F3〈vloss 2.16・E 1.38・応手発見率5.9%・wr 99.8%〉へ外し、互角局面は Spend 非発火で不変〉。ヨセ〈手数AND未確定点・sticky・parity9と同一判定〉は**net から「自手の意外さ」own_rare を外し**〈`enigma9_own_rarity_weight`＝ヨセ重み0・spec 追記6・2026-08-22。ヨセは E も reply_rare も横並びに潰れるので own_rare が順位をそのまま決め「予算内で最も humanPolicy の低い手」が機械的に選ばれていた＝実測 校正局 move 53 で 最善 E9〈hp 95.7%〉ではなく J8〈hp 0.1%・意外さ +0.996〉を 0.27目払って採用。own_rare は研究した定跡を外すための 序盤〜中盤の道具で、一本道のヨセでは「人間が打たない手」にしかならない＝jigo の `jigo_endgame_humanstyle` と同じ理由。ヨセの外しは E と応手の見つけにくさ＝本物の罠だけで正当化する。非ヨセ手番はビット同一〉、lead − `enigma9_target_score`(2) の余剰だけを外し予算にし、余剰が無ければ最善手で**2目勝ち〜持碁**を確保、劣勢は最善手で粘るだけ＝勝てない碁は僅差で負けてよい。全分岐が「最善手を打つ」に倒れるフェイルセーフ。実測: 校正局黒25判断バッチで Top1 56%〈=44%外し〉・平均損失0.03目・Top5 96%、序盤 move 2 は F7〈own_hp 10%・応手の見つけやすさ17%・検証損失0.29目〉へ外し、ヨセ+4.4は予算内候補なしで最善、劣勢白は子クエリ0本で即最善）。

難解には**13路版の独立戦略 `ai:enigma13`（難解（13路））**もある（2026-08-10・spec 追記2。実装は Enigma9Strategy をクラス属性〈`BOARD_LEN`/`KEY_PREFIX`/`LABEL`/`SETTING_DEFAULTS`・sticky フラグ `game._enigma13_endgame`〉でパラメータ化したサブクラスで `generate_move` は非オーバーライド＝選択則・消費モード・ヨセ予算・フェイルセーフは9路版と同一、既定値だけ13路へスケール: max_loss 1.5〈候補天井3.0＝「2目未満」は挽回が難しい9路向けの締め方で、13路は悪手フィルタ比3.3→5.6でスケール〉・large_lead_max_loss 8.0〈jigo の13/19路既定と同値〉・endgame_move 75・unsettled_max 16〈≒169点の10%〉。**13路の実戦校正は未実施**）。

さらに**19路版の独立戦略 `ai:enigma19`（難解（19路））**もある（2026-08-12・spec 追記4。13路版と同じ方式＝Enigma9Strategy のクラス属性差し替えサブクラス〈sticky フラグ `game._enigma19_endgame`〉で `generate_move` は非オーバーライド、既定値だけ19路へスケール: max_loss 2.0〈候補天井4.0＝悪手フィルタは13路と同じ5.6だが盤が広く挽回機会が多いので一段開ける。5.6までは開けず「難解だが悪手ではない」帯に留める〉・large_lead_max_loss 8.0〈jigo の13/19路既定と同値〉・endgame_move 150〈jigo の19路ヨセ委譲既定・deception phase3 開始と同じ〉・unsettled_max 36〈≒361点の10%〉。**19路の実戦校正は未実施**）。

## Enigma9Strategy（`ai:enigma9` / 難解（9路））

9路専用。序盤〜中盤は損失上限と勝率フロアの内側で「**相手が正しく応じることが最も難しい手**」
へ積極的に外し、相手の研究した定跡・手筋を無効化する。ヨセは lead − target の余剰だけを
外し予算にし、余剰が無ければ最善手で **2目勝ち〜持碁**を確保する。劣勢時は最善手で粘るだけ
（勝てない碁は僅差の負けでよい、が要件）。設計: `2026-08-10-enigma9-strategy-design.md`。

**難解さの尺度（目数スケールで合算）**: 候補ごとに子局面をプローブ（クリーン500visits +
humanSL 9段 humanPolicy 8visits・全並列）し、
`net = E + reply_rare + own_rare − max(0, 検証済み損失)` の最大の手を打つ
（最善手も同じ尺度でスコアし、`enigma9_net_margin` 以上上回る挑戦者だけ外す）。

- **E（期待お仕置き）** = humanSL 9段の応手分布で重みづけた相手の期待損失
  （応手損失は子局面解析から応手側視点・基準は visits>=10 の最善応手・1応手 8.0 目 cap）
- **reply_rare** = 「損失 0.3 目以下の十分な応手のうち hp 最大」の意外さ（hp 0.25 以上で 0）
  ＝要件「相手の最善応手の humanPolicy が低い手」の実装（十分な別解の見落とし防止つき）
- **own_rare** = 自手の humanPolicy の意外さ＝要件「humanPolicy が低い高スコア手」の実装。
  **ヨセでは重み 0＝この項を使わない**（`enigma9_own_rarity_weight`・spec 追記6・2026-08-22）:
  ヨセは E も reply_rare も候補間で横並びに潰れるので own_rare が net の順位をそのまま決め、
  **予算内で最も humanPolicy の低い手が機械的に選ばれる**（実測 校正局 move 53・白 lead+5.6:
  最善 E9〈E 0.19・hp 95.7%〉を差し置いて J8〈E 0.32・hp **0.1%**・net の +0.996 が意外さ〉を
  0.27 目払って採用＝罠の価値は E 差 0.13 目しかない）。own_rare は「相手の**研究した定跡・
  手筋**を外す」ための項で、知識が残っている序盤〜中盤の道具＝ヨセでは「人間が打たない手」に
  しかならない（jigo の `jigo_endgame_humanstyle` と同じ理由）。ヨセの外しは E と
  reply_rare＝**本物の罠**だけで正当化する。**非ヨセ手番はビット同一**（重み 1.0 のまま）。
  修正後の実測: move 53 は J8 net 1.05→0.10 < E9 0.22 で**最善手に戻る**、move 35 は
  E=1.76・検証済み損失 −0.03 目の**本物の罠**なので従来どおり外す。設定キーは増やさない
  （固定挙動）。**E が高ければヨセでも hp の低い手は打ちうる**（move 35 の E4 は hp 3.7%）＝
  完全に塞ぐなら候補への humanPolicy 下限が次の一手＝2026-12-17 に `enigma*_min_own_hp`（自然さの床・既定 OFF）として実装
- **攻め合い1手差の積極形成**は専用検出なし＝「相手の並みの応手が大損する」局面は E が
  構造的に高く、安全ゲート（cap + 勝率フロア、どちらも相手最善応手込みの探索値）が
  「間違えなければ勝てる場合のみ」を担保する

| キー | 意味 | 候補値 | 既定 |
|---|---|---|---|
| `enigma9_max_loss` | 1手あたり損失上限（目）。**互角では候補値の天井 1.8＝2目以上の損失手を封じる** | 0.3〜1.8 | 1.0 |
| `enigma9_large_lead_max_loss` | **勝勢時の勝負手損失上限（目）**。budget = lead − target が max_loss を超える間だけ cap をここまで緩和し、net の損失項を cost_weight = max_loss/budget に割引（`enigma9_spending_plan`）。ヨセに入ると無効 | 2/3/4/5/6/8 | **5.0** |
| `enigma9_min_winrate` | 着手後の勝率フロア（打つ側視点） | 20〜50% | 0.3 |
| `enigma9_net_margin` | 外しに要求する難解さの差（0=同点でも外す） | 0.0/0.2/0.3/0.5/1.0 | **0.0** |
| `enigma9_target_score` | ヨセの目標差（目）。勝勢予算とヨセ予算の両方の基準 | 0/1/2/3 | 2.0 |
| `enigma9_aim_jigo` | **ON で狙いを「持碁〜2目以内の負け」に差し替え**（優先度 持碁 > 2目以内の負け > それ超。target_score は無視・内部 target=`ENIGMA9_JIGO_TARGET`(-1.0) 固定＝許容帯 [-2,0] の中心でパリティ非依存。勝率フロア無効化＝安全条件は「cap <= lead−target＝着手後も target を割らない」の1本（中盤は `enigma9_aim_cap`・ヨセは既存予算）。lead<=target は最善手で維持/挽回。勝勢の削りは既存消費モード流用＝大差でも露骨な大損失手は打たない。削り切れない大差は僅差勝ちで終わりうる。spec 追記5） | bool | **false** |
| `enigma9_endgame_move` | ヨセ切替手数（AND の片側・sticky） | 22/26/30/34/38 | 30 |
| `enigma9_unsettled_max` | ヨセ判定の未確定点上限（AND の片側） | 4/6/8/10/12 | 8 |
| `enigma9_locality_stddev` | own_rare を「相手の直前手／KataGo 最善手」の2アンカー max Gaussian（σ=この値）で減衰させ、net の同点帯では最もアンカーに近い手を採る。0=OFF＝採用判断・解析条件とも従来とビット同一。9路は既定 OFF・GUI/config の不変条件維持のために露出（9路は問題なしとの報告） | 0/1.5/2/2.5/3 | 0（OFF） |
| `enigma9_locality_slack` | 同点帯の幅（目相当）。stddev>0 のときだけ効く | 0/0.2/0.3/0.5/1.0 | 0.3 |
| `enigma9_opening_humanstyle_moves` | **序盤の HumanStyle 9段委譲（2026-09-04）**。対局の手数 `cn.depth` がこの値未満の手番は難解の選択パイプラインに入らず `HumanStyleStrategy(human_kyu_rank=-8, modern_style=True)`＝rank_9d としてそのまま打つ（純関数 `enigma9_opening_handoff`・jigo の `jigo_endgame_humanstyle` の鏡像・非 sticky＝手数だけで決まる。分岐は盤サイズゲートの直後で ponder はこの手番では起動しない）。手数以上の手番は解析条件・採用判断ともビット同一。9路は既定 OFF・キー集合の不変条件のために露出 | OFF/1〜30 | 0（OFF） |
| `enigma9_gamble_until_move` | 13路と同じ機構（`enigma13_gamble_*` 参照）。**未校正**（目安は 13路の 35 を盤の点数比でスケールした 16） | OFF/8/10/12/16/20 | **0（OFF）** |
| `enigma9_gamble_min_winrate` | 同上 | 25/30/35/40/45% | **0.35** |
| `enigma9_gamble_min_delta_e` | 同上 | 0.3/0.5/0.7/1.0/1.5 | **0.5** |
| `enigma9_overdraft_deficit` | 13路と同じ機構（`enigma13_overdraft_*` 参照）。**未校正**（9路はログの代理集計でリード 8 目未満に大きい罠が 0%＝ほぼ発動しない見込み） | OFF/1/1.5/2/2.5/3/4/5 | **0（OFF）** |
| `enigma9_overdraft_answered_max` | 同上 | −1/0/MAX | **0** |
| `enigma9_overdraft_min_fooled_lead` | 同上 | 1/2/3/5/8 | **2.0** |
| `enigma9_overdraft_probes` | 同上 | 4/6/8/12 | **6** |
| `enigma9_underdog_until_move` | 13路と同じ機構（`enigma13_underdog_*` 参照）。**未校正**（9路はリード 8 目未満に大きい罠がほぼ無い＝ほぼ発動しない見込み） | OFF/12/16/20/24 | **0（OFF）**・目安 16 |
| `enigma9_underdog_deficit` | 同上 | 1/1.5/2/2.5/3 | **2.0** |
| `enigma9_underdog_probes` | 同上 | 4/6/8/10/12 | **6** |
| `enigma9_min_own_hp` | **自然さの床（2026-12-17・spec `2026-12-17-enigma-natural-floor-design.md`）**。最善手以外へ外す手に「9段 humanPolicy（親局面の humanSL 8visits）>= この値」を求める。判定は候補を選んだ後・**子局面を読む前**（2026-12-20・spec `2026-12-20-enigma-floor-first-design.md`。床で落ちる手は読まない。それまでは読んだ後に落としていた＝選ぶ手は同じで時間だけ減った）＝**通常の外し・賭け罠・捨て身の罠・劣勢演出の罠のすべてに効く**（罠の経路には従来 hp の条件が一つも無かった）。最善手は落とさない（9段の第一感と KataGo の最善手が違う局面はそのまま＝床では直らない）。候補の選び方・残る候補の解析条件は不変で採用だけを狭める。0 = OFF＝ビット同一（親 humanSL と子局面を 1 バッチで撃つ従来の形）。ログ `Drop <gtp>: own hp … < floor … (raw …, not probed)`（検証済みの損 vloss は出ない）、`Over` 行の末尾にも `own_hp=` を出す。原因の要約: own_rare = 1 − hp/0.25 は **hp が低いほど加点**で下限が無く（hp 0 で +1 net）、勝勢の消費モードで損失の重み cost_weight が 0.1〜0.3 に下がると +1 net が 3〜10 目の損失に相当する。9路は未計測 | OFF/0.2%/0.5%/1%/2%/5% | **0（OFF）** |

**own_rare の「応手自明」減衰（2026-09-01・9/13/19路共通・spec 追記11）**: `enigma9_net_score` の own_rare 項は `enigma9_own_rare_find_gate(find_hp)` で減衰する＝find_hp <= `ENIGMA9_OWN_RARE_FIND_FADE`(0.85) は 1.0（**ビット同一**）、0.85→1.0 で線形に 0。reply_rare は find >= 0.25 で 0 に張り付き「それ以上自明」を罰しないのでここが唯一の穴だった。E・reply_rare は不変＝find が高くても E で勝つ本物の罠（同 move 38 C11: E=0.84・find=0.715・own_rare 抜きでもnet 0.50 > 0.02）はそのまま採る。線形ランプなのは find_hp の run 間分散 ±0.05〜0.09 で崖だと境界の採否が反転するため。回帰: `tests/test_ai_enigma9.py::TestOwnRareFindGate`。

**勝勢時の消費モード（追記1・2026-08-10）**: 初戦の実戦ログ `game_20260810_193156`（白番）で、
リード +6〜+38 の中盤後半が **cap 1.2 で admissible=0 の連続＝強制最善手**になり「一致率が
異常に高い・2目以上の損失手ゼロ」というユーザー報告が出た。対処は lead 予算の cap 緩和＋
**損失項の予算比例割引**（cap を広げるだけでは `net = 難解さ − 損失` の等価コストで 3〜5目の
勝負手が必ず負けるため）。`net = E + rarities − (max_loss/budget)·vloss`、cap =
clamp(budget, max_loss, large_cap)。budget→max_loss で cost_weight は連続的に 1 へ戻り、毎手
消費すると lead は target+max_loss 近傍へ収束＝2目差勝ちへ向かって余剰を難解さに変換する。
実測（復元 SGF `calibration-data/enigma9/enigma9-vs-human-20260810-white.sgf`）: move 21
（lead +12.6）で admissible 1→15・**F3（vloss 2.16・E=1.38・応手発見率 5.9%・wr 99.8%）へ外し**、
move 15 では 3目の候補が「高くても難解でない」（E 0.06・find 0.92）と正しく却下され最善
（それ自体 E 2.23 の罠手）を維持。互角（parity9 校正局 move 2）は Spend 非発火で従来どおり。

モジュール定数: `ENIGMA9_SHORTLIST=8` / `ENIGMA9_CHILD_VISITS=500` /
`ENIGMA9_HP_CHILD_VISITS=8` / `ENIGMA9_HUMAN_PROFILE=rank_9d` /
`ENIGMA9_POOL_MIN_VISITS=1` / `ENIGMA9_TRUSTED_VISITS=10` /
`ENIGMA9_REPLY_REF_MIN_VISITS=10` / `ENIGMA9_REPLY_MIN_VISITS=2` /
`ENIGMA9_PUNISH_CAP=8.0` / `ENIGMA9_ADEQUATE_LOSS=0.3` / `ENIGMA9_HP_BOOK=0.25` /
`ENIGMA9_W_REPLY_RARE=1.0` / `ENIGMA9_W_OWN_RARE=1.0` / `ENIGMA9_OWN_RARE_FIND_FADE=0.85`（own_rare の「応手自明」減衰の開始 find_hp・下記） / `ENIGMA9_MIN_BUDGET=0.05` /
`ENIGMA9_FAST_YOSE_MARGIN=0.5`（監視モードのヨセで Probe を省ける余剰の余裕・目） /
`ENIGMA9_PONDER_REPLIES=5`（着手後の先読み応手数＝humanSL 順 top-K・0で無効） /
`ENIGMA9_PONDER_WAVE2=2`（子プローブ wave2 まで温める応手数） /
`ENIGMA9_PONDER_LANES=3`（先読みジョブの同時実行本数） /
`PRIORITY_ENIGMA_PONDER=-50`（constants.py）

## 着手時間の短縮と先読み（ponder）

難解（9/13/19路共通）は**着手時間を短縮済み**（2026-08-11・精度不変・spec 追記3。実測13路ウォームの内訳は 通常解析0.6〜0.75秒・親humanSL 0.05〜0.27秒・プローブバッチ×8 1.2〜1.44秒＝支配項。(1) 親 humanSL クエリを 8visits 化し `_probe_children(parent_hp=True)` で子局面プローブと同一バッチ並列発行〈humanPolicy は root NN 出力で visits 非依存だが**別プロセス間では ±0.05〜0.09 揺れて上位10手の順位も入れ替わる**＝TensorRT バッチ非決定性。1000v 同士でも同幅なので 8visits 化は既存分散に上乗せなし、を別プロセス A/B で確認〉、(2) **着手後の先読み**＝着手を返す直前に相手の有力応手 top-5〈humanSL 9d の応手分布順＝追記9・2026-08-27。旧 KataGo本命1+humanSL2 は13路監視対局148局面の実測で的中 50%→humanSL順 top-5 62%〉の局面と、上位2手はその解析の top-8 候補の子プローブも、使い捨て複製ゲーム経由・優先度 `PRIORITY_ENIGMA_PONDER`(-50)・価値順のレーン（`PonderLanes`・同時3本＝KataGo は priority で並べ替えるだけで同時実行を絞れず、全部同時に出すと有力な応手から温まり切らない）で先回り発行し **NN キャッシュだけ温めて結果は捨てる**〈判定影響ゼロ。発火は自分=AI かつ 相手=人間のときだけ＝`_ponder_applies`。残骸は Game.play の `_cancel_enigma_ponder`〈相手の着手が入った瞬間に gen を進めて回収。**terminate だけではワーカーの sim 構築約0.1秒より速い応手に空振りする**ため、gen は `_start_ponder` の同期部で捕獲してワーカーに渡す。この掃除が無いと実クエリが温めと GPU を取り合い 1.6→4.4 秒に伸びた実測あり〉＋ generate 冒頭の保険 `_cancel_ponder` の2段〉、(3) per-move 時間ログ `着手決定に X.X 秒`〈OUTPUT_INFO・tsumego と同形式〉。実測: generate 8局面×2run 平均 1.04→0.89 秒、先読み**的中時**の次手番は 通常解析+generate 0.92〜1.09 → **0.35〜0.48 秒**〈プローブバッチ 0.45〜0.64 → 0.08〜0.11 秒〉、外れは従来どおり）。

さらに**監視モードでは先読みを一本化し自ノード解析を後回しにする**（2026-08-27・精度不変・spec 追記9。監視スレッドは新規対局をまたいで生きるのに `Game` を作り直すと `board_watch_active`/`prefetch_replies` が初期値に戻るバグで、2局目からヨセの Probe 省略〈追記7〉も応手先読みも黙って死んでいた＝`apply_game_watch_flags` を `_do_new_game` からも呼ぶ。逆に1局目は ponder 3本＋先読み 5本＋自ノード解析の root 9本が横並びで走り約2.8秒の考慮時間で何も温まり切らず的中 28%＝ponder が発火した着手では `_maybe_board_watch_prefetch` は撃たない。自ノードの 2000visits 解析は監視モードで ponder が armed なら fast だけにし、フルは温めの後に ponder が発行〈`_enigma_ponder_defers_own_analysis`〉。詳細は下の「盤面監視モードの先読みの再設計」・実測は `enigma-history.md`）。

さらに**盤面監視モードのヨセは追加クエリを削って即応する**（2026-08-23・精度不変・spec 追記7。実測 9路監視対局 `game_20260823_024656`: ヨセ前 0.0〜0.4秒 に対しヨセ 0.7〜1.7秒で、支配項はヨセ判定クエリ Probe〈2000visits・ownership=True・wRN=0〉の **1.1秒**＝ownerMap の有無が違うので既存の応手先読みでは温まらない。(1) cap は `min(max_loss, lead−target)` なので余剰が `max_loss + ENIGMA9_FAST_YOSE_MARGIN`(0.5) 以上＝**飽和帯では cap が lead によらず max_loss** ＝ `enigma9_yose_probe_skippable` が真の手番だけ Probe を省き通常解析 root の scoreLead〈wRN=0.04〉で決める＝**採用判断はビット同一のままクエリ0本**。適用は ヨセ sticky 後 × `game.board_watch_active` の AND で、**接戦〈余剰がそれ未満＝lead がそのまま予算になる帯〉は従来どおり Probe を撃つ**＝目差が予算を決める局面の精度は落とさない。実測14手番は lead 5.77〜34.48・cap 全部1.60＝全部が飽和側。(2) 接戦で残る Probe は `game.board_watch_probe_warm` を立てて監視モードの応手先読み `_board_watch_prefetch_worker` に同条件〈ownership=True・wRN=0・visits既定〉の温めを1本足させる〈結果は捨てる・的中率 top-5 68.7%〉。ponder でなく先読み側に置いたのは、接戦のヨセが `cap <= MIN_BUDGET` の早期 return に倒れて ponder が発火しないため）。

**着手時間の短縮（2026-08-11・精度不変・9路/13路共通・spec 追記3）**:
(1) **親 humanSL クエリの 8visits 化＋バッチ統合**＝`_probe_children(parent_hp=True)` で
子局面プローブと同時発行（旧実装は既定 visits=config max_visits(1000) の humanSL 解析を
逐次で待っていた。humanPolicy は root NN の出力で visits に依らないが **run 間では
TensorRT バッチ非決定性で揺れる**〈別プロセス実測: 1000v 同士でも max|Δ|=0.086・
上位10手の順位入替。8v vs 1000v の差はそのレンジ内〉＝visits を落としても既存分散に
上乗せなし)。
(2) **着手後の先読み（ponder）**＝`_start_ponder`/`_ponder_worker`。着手を返す直前に
選択手の humanSL プローブ（相手の応手分布）から応手 top-5（`enigma9_ponder_order`＝humanSL 順。
**2026-08-27 追記9で KataGo 本命1+humanSL 2 から変更**、下記）を選び、使い捨て複製ゲームで
wave1: 応手後局面を GUI の通常解析と同条件（visits/ownership=config 解決）で解析 → wave2:
上位2手についてその top-8 候補（order 順）の子プローブ（clean 500v + humanSL 8v）を
`_probe_children` と同条件で発行。ジョブは `enigma9_ponder_jobs` の価値順（root#1, root#2,
wave2#1, root#3, wave2#2, root#4, root#5）を `PonderLanes` で同時3本ずつ流す。
**難解＋の終局レポート引き下げ ON のときだけ（第2世代 Task 4・2026-12-21）**、wave2 は先に応手後局面の親 humanSL（`_probe_children(parent_hp=True)` と同条件＝8v・ownership=False）を 1 本撃ち、返った humanPolicy で通常解析に居ない 9段候補（`enigma_inject_human_candidates`・hp >= 0.05 の上位 `ENIGMA_REPORT_INJECT_TOP_K`=4 手）を対象に足してから clean + hp を発行する。done() は単発ラッチで、取り消し・エラー・humanPolicy 欠損・対象なし・全完了のどれでもちょうど 1 回（レーン漏れ＝後ろの own ジョブの飢えを防ぐ）。束 OFF の wave2 は従来のまま（`TestPonderWorker` 無変更）。同じ日に、先読みを呼んでいなかった 3 か所（序盤の劣勢 `Deficit: played`・最善手の差し替え `Deficit swap: played`・序盤の 9段委譲の自然な手 `Natural: played … (opening`）にも `_start_ponder` を足した（束の ON/OFF を問わない・`_opening_fast()` の窓では呼ばない＝補充の 0.3 秒の空きを潰さない）。序盤の劣勢は束 OFF でも子局面を `_turn_probe_cache` に残す（差し替えの先読みが使う・束 OFF の選択はこのキャッシュを読まない）。終局帯の入れ替え（`Terminal swap:`）は子局面プローブが無いので先読みしない。
**結果は全部捨てる＝判定影響ゼロ**。
発火は 自分=AI かつ 相手=人間 のときだけ（`_ponder_applies`。デバッグスタブ／バッチ評価／
AI 同士では発火しない）。残骸の掃除は2段: 主経路 `Game._cancel_enigma_ponder`（**相手の
着手が入った瞬間**に terminate。相手が消化前に応手すると実クエリが温めと GPU を取り合い
1.6→4.4 秒に伸びた実測への対処）＋保険 `_cancel_ponder`（generate 冒頭・GUI を経ない経路用）。
(3) **per-move 時間ログ** `[Enigma13Strategy] 着手決定に X.X 秒`（OUTPUT_INFO＝debug_level 0 でも
ゲームログに残る）。

**盤面監視モードのヨセの即応（2026-08-23・精度不変・spec 追記7）**: 秒読みのある実戦
（`board_watch` で対局アプリを監視している間）向けに、ヨセの追加クエリを2方向で削る。
実測の内訳（`game_20260823_024656.log`・9路・監視モード）は ヨセ前 0.0〜0.4 秒に対しヨセ
0.7〜1.7 秒で、**支配項はヨセ判定クエリ（Probe＝2000visits・ownership=True・wRN=0）の 1.1 秒**。
応手先読み（`_maybe_board_watch_prefetch`・ownership なし）では ownerMap の有無が違って
別のキャッシュエントリになるため1秒も速くならない。
(1) **飽和帯では Probe を撃たない**（`enigma9_yose_probe_skippable` / `_fast_yose_lead` /
`ENIGMA9_FAST_YOSE_MARGIN`=0.5）＝cap は `min(max_loss, lead − target)` なので、余剰が
`max_loss + margin` 以上なら cap は lead の値によらず max_loss ＝ **採用判断はビット同一**の
まま追加クエリ 0 本にできる。lead は通常解析 root の scoreLead（wRN=0.04＝Probe の wRN=0 より
僅かに揺れるぶんが margin）。**接戦（余剰が `max_loss + margin` 未満＝lead がそのまま予算に
なる帯）は従来どおり Probe を撃つ**＝目差が予算を決める局面の精度は落とさない。適用は
ヨセ sticky 後だけ（ヨセ突入の判定には ownership が要る）× `game.board_watch_active` が
真のときだけ。実測ログのヨセ14手番は lead 5.77〜34.48・cap 14本とも 1.60＝全部が飽和側。
(2) **接戦で残る Probe は先読みで温める**＝戦略が撃った手番に `game.board_watch_probe_warm` を
立て、`_board_watch_prefetch_worker` が応手 top-K の子局面へ**同条件**（ownership=True・
wRN=0・visits 既定）のクエリを1本ずつ足す（結果は捨てる＝判定影響ゼロ・的中率 top-5 68.7%）。
監視 OFF では `_stop_board_watcher` が `board_watch_active` / `board_watch_prefetch_replies` /
`board_watch_probe_warm` を戻す。ログは `Endgame budget: lead~… (watch: probe skipped)`。

**盤面監視モードの先読みの再設計（2026-08-27・精度不変・9/13/19路共通・spec 追記9）**:
ユーザー要望「難解の監視対局（特に13路）の着手をさらに速く」。今日の13路監視対局
（`game_20260827_155133`・70手）は 1手の root 解析＋`着手決定` が中央値 **2.1 秒**（ヨセ前 1.85 /
ヨセ 2.2。先読み的中 0.2〜0.9・外れ 2.4〜3.0）。原因3つとも解析条件・採用判断はビット同一のまま直した。
(1) **監視フラグが新規対局で落ちるバグ**: `_do_new_game` は `Game` を作り直すので
`board_watch_active` / `board_watch_prefetch_replies` が初期値に戻るのに、監視スレッド（kind="game"）は
生き続ける。セッション2局目では追記7の Probe 省略が一度も発火せず（lead 16〜17 なのに `probe skipped`
0件＝ヨセ31手 × Probe 中央値 1.1 秒）、応手先読みも 0 本だった。`board_watch.apply_game_watch_flags` を
`_do_board_watch_start` と `_do_new_game`（kind=="game" のとき）の両方から呼ぶ。
(2) **温めの一本化**: 1局目は逆に ponder 3本＋応手先読み 5本＋自ノード解析＝2000visits の root 9本が
横並びで走り、アプリの約 2.8 秒（考慮時間の下限推定・中央値）では何も温まり切らず的中 28%。
`_maybe_board_watch_prefetch` は `_enigma_ponder_owner == node.move.player`（ponder がこの着手で
発火済み）なら撃たない。ponder が発火しない手番（早期 return）は従来どおり先読みが担当し、
`board_watch_probe_warm` の Probe 温めは ponder 側の root ジョブにも同条件で足した。
(4) **自ノード解析を後回し**: 着手直後の自ノード 2000visits 解析（1.6〜2.1 秒）が温めと GPU を
分け合っていた（KataGo は priority で並べ替えるだけで同時実行を絞らない）。監視モードで ponder が
armed なら `Game.play` は fast（100v）だけ出し（`_enigma_ponder_defers_own_analysis`）、フルは
ponder の own ジョブが温めの後に発行（相手が先に打てば fast のまま＝表示だけの差）。温めを
1本も出せない手番はその場でフル解析（`issue_own_now`）。
GPU 予算の目安: 2000visits ≒ 1 本・4 本で飽和（1本 1250v/s・4本 2500v/s）、アプリ考慮時間の下限推定
中央値 2.8〜4.8 秒 ≒ 7〜12k visits ＝ root 5本（10k）がちょうど収まる規模。
回帰: `tests/test_ai_enigma9.py`（TestPonderOrder/Jobs/Lanes/Worker/WorkerFallback 14件）、
`tests/test_board_watch_prefetch.py`（prefetch の譲り・fast 解析・フラグ復元 9件）。
GUI 実戦での確認: 2局目以降のログに `(watch: probe skipped)` が出る／`Ponder: warming replies`
が5手／ponder が発火した手番に `board_watch prefetch:` が出ない／的中率は `ponder_pick_probe.py`
と同じ集計で測れる。

## 終局帯の処理

さらに**終局帯では難解さの選択をせず 9d の終局処理に倣う**（2026-08-28・spec 追記10。area scoring では終局後も自陣埋めが 0 目損で候補に並び KataGo 最善手が pass にならないため、旧実装〈`best_gtp == "pass"` のときだけパス〉は「最も難解な 0 目損の埋め手」を打ち続けた＝実測 game_20260828_064054 move 57: pass 3位・損失 0.07・0 目損の候補 25 手 → H1。**pass が候補に居て損失 < 0.5**〈`_AREA_PASS_MARGIN`＝盤上に 0.5 目以上の手が無い〉の手番だけ、(1) 相手の直前パス → パス〈pass の損失が 0.5 以上でも ownership を1本撃ち全点 |o| >= 0.9 ならパス＝chinese ルールは未取り込みの死石を生きと数えるので pass が 126 目損に出るが終局すれば ownership どおり。未決着ならば最善手〉、(2) humanSL 9d 8visits の最上位が pass → パス〈他5戦略の `_area_scoring_should_pass` と同じ判定〉、(3) 9d 最上位の盤上の手が KataGo 候補で損失 < 0.5 → その手〈ダメ・死石の取り込み・ツギ〉、(4) 最善手。帯の外はビット同一。「PV に pass が現れたらパス」は相手のパスを拾うので却下〈同 065952 move 80: PV に pass が並ぶのに自分の pass は 126 目損＝chinese ルールでは死石の取り込みが残っている〉。改修後の実測は 064054@57 → J3〈9d 36.1% > pass 19.9%〉、065952@82 → J8〈9d 52.8%・pass 0%〉、帯の外は不変）。

**終局帯では難解さの選択をしない（2026-08-28・9/13/19路共通・spec 追記10）**: area scoring
（chinese）では終局後も自陣埋めが 0 目損の候補として並ぶので KataGo の最善手が pass に
ならず、旧実装（`best_gtp == "pass"` のときだけパス）は「最も難解な 0 目損の埋め手」を
選び続けた（実測 `game_20260828_064054` move 57・白 AI・lead +5.65: pass は 3位・損失 0.07 目、
0 目損の候補 25 手 → H1 へ外し。`game_20260828_065952` move 82: pass 17位・損失 0.2 → A9）。
判定は **pass が KataGo 候補に居て損失 < `_AREA_PASS_MARGIN`(0.5)**（＝盤上に 0.5 目以上の
手が無い帯）のときだけ走り、その手番は難解さの採点（子プローブ）に入らない:
(1) 相手が直前にパス → pass の損失 < 0.5 ならパス（クエリ0本）、そうでなければ ownership を
1本撃ち（ヨセ Probe と同条件・2000v・wRN=0）**全点 |o| >= `ENIGMA9_SETTLED_ABS`(0.9) ならパス**
（`enigma9_board_settled`。pass が大損に出るのは chinese ルールが未取り込みの死石を生きと
数えるためで、終局すれば ownership どおりに数えられる＝実測 `065952` @82+4: pass 126 目損なのに
全81点 |o| >= 0.97。旧実装は白がパスし続ける中で死石を 25 手かけて1子ずつ取り込んだ）、
未決着点があれば最善手（外しはしない＝惑わす相手はもう居ない）、(2) humanSL 9d（プローブバッチの親 humanSL と
同条件の 8visits・`_probe_children([], ..., parent_hp=True)`）の最上位が pass → パス
（`enigma9_terminal_pass`＝他5戦略の `_area_scoring_should_pass` と同じ `_pass_preferred`）、
(3) 9d の最上位の盤上の手が KataGo 候補で損失 < 0.5 → その手（`enigma9_terminal_move`）、
(4) それ以外は最善手。**pass の損失が 0.5 以上の手番はビット同一**。
回帰: `tests/test_ai_enigma9.py` `TestTerminalHelpers` / `TestTerminalEndToEnd`（21件）。

## 候補の検証（二段の漏斗と同深さ検証）

**二段の漏斗と同深さ検証**（2026-08-10 実測で確定）: 9路の通常解析は visits を 1〜3 手に
集中させるため、`visits>=10` のプールでは外し候補が 0〜1 手しか残らない（実測 move 8:
74手中2手）。プールは `visits>=1` まで広げ、**採否と net の損失は子局面プローブの検証値**
（最善手の子局面 root との scoreLead 差）で確定する。浅い候補の生 loss は打つ側に楽観的
＝「生 loss > cap ⇒ 真 loss > cap」なので事前足切りの向きは安全、偽に安い蜃気楼は検証
cap が落とす（実測 move 2: 生 0.15 → 検証 0.29）。**1visit の生 loss が悲観側に壊れて
足切りされる手は救えない**（全手プローブは 15〜20 秒/手で却下）＝既知の限界。

## 共通オプション

### 持碁〜2目以内の負けを狙う（aim_jigo）

難解（9/13/19路共通）には**持碁〜2目以内の負けを狙うオプション** `enigma{9,13,19}_aim_jigo`（bool・既定OFF）がある（2026-08-14・spec 追記5。優先度 持碁 > 2目以内の負け > それ超の負け。ON で target を `ENIGMA9_JIGO_TARGET`(-1.0) に固定＝許容帯 [-2,0] の中心でパリティ非依存（整数コミの偶数目差 0/±2 も半目コミの ±0.5/±1.5 も両隣が帯内。0 狙いは検証ノイズ ±0.3 の上振れがそのまま勝ち＝帯の外）、`target_score` は無視。**勝率フロアは無効化**＝意図して勝率50%を割りに行くモードでは勝率で安全を測れない（ヨセで lead が僅かに負＝設計どおりの局面ほど探索値の勝率が急落し正当な外しを全部ブロックする）ので、安全条件は「検証済み損失 <= cap <= lead−target＝着手後も target を割らない」の1本＝中盤 cap もヨセ予算と同じ式で頭打ち（純関数 `enigma9_aim_cap`）。lead <= target なら最善手で維持/挽回＝「2目超の負けを避ける」と「持碁へ寄せる」を同じ1本で実装。勝勢の削りは既存の消費モードを target=-1 で流用＝1手の損失は `large_lead_max_loss` で頭打ち・選択は難解さ net 最大なので**大差でもバレる大損失手は打たない**（そのぶん削り切れない大差は僅差勝ちで終わりうる）。OFF 時は cap・min_wr・target とも従来値＝解析条件も採用判断もビット同一）。

### 局所性（locality_stddev / locality_slack）

13/19路には**局所性オプション** `enigma{13,19}_locality_stddev` / `_locality_slack`（2026-08-25・既定 OFF・9路にも既定 OFF で露出・spec `2026-08-25-enigma-locality-design.md`）がある＝13路実戦ログでは外した手の 69% が最善手からチェビシェフ距離 4 以上で、序盤は E≈0 のまま own_rare だけで別の隅へ飛ぶ（追記6 のヨセと同じ「own_rare が順位を決める」構造の序盤版）ため、own_rare を相手の直前手／KataGo 最善手の近傍で減衰させ、net の同点帯では最も近い手を採る。明確に優る遠い罠は帯の外なので残る。

### 序盤の HumanStyle 9段委譲（opening_humanstyle_moves）

さらに**序盤の HumanStyle 9段委譲** `enigma{9,13,19}[plus]_opening_humanstyle_moves`（2026-09-04・13/19路は既定 20 手・9路は既定 OFF）がある＝対局の手数がこの値未満の手番は難解の選択に入らず rank_9d としてそのまま打つ（jigo のヨセ委譲の鏡像・純関数 `enigma9_opening_handoff`・難解＋は `generate_move` 非オーバーライドなので継承）。

### 序盤の賭け罠（gamble_*）

難解 / 難解＋（9/13/19路共通）には**序盤の賭け罠オプション** `<prefix>_gamble_until_move` / `_gamble_min_winrate` / `_gamble_min_delta_e` がある（2026-09-17・既定 OFF＝ビット同一・spec `2026-09-17-enigma-gamble-design.md`）。窓（手数 < until_move）× ヨセ前 × 消費モードでない手番で、「E を最善手より min_delta_e(0.5) 目以上多く買い・十分な応手の hp が 0.25 以下・正しく応じられても勝率が min_winrate(35%) を割らない」挑戦者を net 比較を飛ばして打つ（`enigma9_gamble_pick`＝順位は ΔE − 0.5·vloss）。cap は動かさず、正しく応じられたら素直に劣勢を受け入れて従来の選択で逆転を狙う＝演出用のオプション。rarity 項を資格にも順位にも使わないのは追記12 の失敗モード（珍しさだけに払う外し）を避けるため。**実戦校正は未実施**。

### 捨て身の罠（overdraft_*）

難解 / 難解＋（9/13/19路共通）には**捨て身の罠オプション** `<prefix>_overdraft_deficit` / `_overdraft_answered_max` / `_overdraft_min_fooled_lead` / `_overdraft_probes` がある（2026-09-18・既定 OFF＝ビット同一・spec `2026-09-18-enigma-overdraft-design.md`）。ヨセ前 × 勝勢の消費モード（`cost_weight < 1`）の手番で、リードの予算（lead − target）を超えて払う罠＝「正しく応じられた後のリードが [−D, min(target, answered_max))・十分な応手の hp が 0.25 以下・引っかかった場合（十分でない応手の humanSL 重みつき平均 `enigma9_fooled_punish`）のリードが下限以上・1 手の損失は large_lead_max_loss の 1.5 倍まで」を、通常上限の外側から追加プローブで探し、資格があれば net 比較と勝率フロアを飛ばして `lead_after + E` 最大の手を打つ（`enigma9_overdraft_pick`）。序盤の賭け罠（`cost_weight >= 1`）とは排他。正しく応じられたら素直に劣勢になり、消費モードが切れて実質最善手で打つ＝「リスクを取って、応じられたら負ける」演出用のオプション。**実戦校正は未実施**（9路はほぼ発動しない見込み・19路は未計測）。

### 劣勢演出の罠（underdog_*）

難解 / 難解＋（9/13/19路共通）には**劣勢演出の罠オプション** `<prefix>_underdog_until_move` / `_underdog_deficit` / `_underdog_probes` がある（2026-11-17・既定 OFF＝ビット同一・spec `2026-11-17-enigma-underdog-design.md`）。新しい選択則は作らず**捨て身の罠の経路（追加プローブ・資格・順位）を手数の窓つきで再利用**する。違いは (1) 手数の窓（`depth < until_move`）、(2) **消費モードでない小差のリードでも開く**（捨て身の罠は `cost_weight < 1` だけ。ユーザー設定 max_loss 3・target 2 ではリード 5 目以下に届かず、賭け罠は損失上限と勝率フロアでリード 3〜5 目から負の帯へ届かない＝窓の中の在庫の 58% がこの穴に居た）、(3) 帯の上端を 0 に固定＝応じられたら必ず少し劣勢（捨て身の罠を MAX で使うと順位 `lead_after + E` が穏やかな手を選ぶ＝2026-10 の実戦 26 回中 23 回は応じられてもプラス）、(4) 1 手の損失の天井は `large_lead_max_loss`（1.5 倍ではない）、(5) ΔE >= 0.5 を資格に足す（最善手のほうが大きい罠の手番で打たない）、(6) 通常上限の内側の挑戦者も資格を見る、(7) 追加プローブは visits を問わず帯に等間隔（`enigma9_underdog_probe_picks`）で、調べた候補は罠の候補にだけ回す＝資格のある罠が無い手番は OFF と同じ候補集合で選ぶ（発動しない手番で手が入れ替わらない）。手数の窓の中は捨て身の罠を置き換え、賭け罠より先に判定する。既に劣勢の手番では開かない＝そこからは従来の選択で逆転を狙う。**実戦校正は未実施**（9/19 路は未計測）。

### 自然さの床（min_own_hp）

難解 / 難解＋（9/13/19路共通）には**自然さの床** `<prefix>_min_own_hp`（2026-12-17・既定 OFF＝ビット同一・spec `2026-12-17-enigma-natural-floor-design.md`）がある。床は候補を選んだ後・子局面を読む前に、最善手以外の候補を 9段 hp < 床なら落とす（全経路に効く・最善手は落とさない・残る候補の解析条件は不変。2026-12-20 までは読んだ後に落としていた＝19路 1% の実戦ログでは読んだ子局面の 6〜9 割を捨てていた。**落とした枠に別の候補を入れない**＝入れると選ぶ手が変わる。spec `2026-12-20-enigma-floor-first-design.md`）。**9段の第一感と KataGo の最善手が違う手番（最善手を打って差し替えられた手番＝19路 4・13路 26）は床では直らない**（最善手を下げる変更は別の問題として扱う）。**実戦校正は未実施**（19路＋はユーザーローカルで 1% を ON）。

## Enigma13Strategy（`ai:enigma13` / 難解（13路））

13路専用。**実装は Enigma9Strategy と共有**（`ai.py` の `Enigma13Strategy` は
`BOARD_LEN` / `KEY_PREFIX` / `LABEL` / `SETTING_DEFAULTS` を差し替えたサブクラスで、
`generate_move` はオーバーライドしない＝選択パイプライン・二段の漏斗・同深さ検証・
勝勢時の消費モード・ヨセ予算・フェイルセーフ・モジュール定数（`ENIGMA9_*`）は
すべて 9 路版と同一）。sticky ヨセフラグは `game._enigma13_endgame`、ログタグは
`[Enigma13Strategy]`。設計: `2026-08-10-enigma9-strategy-design.md` **追記2**。

| キー | 意味 | 候補値 | 既定 |
|---|---|---|---|
| `enigma13_max_loss` | 1手あたり損失上限（目）。「2目以上打たない」は挽回が難しい9路の要件で、13路は悪手フィルタ比（3.3→5.6）に合わせ候補天井 3.0 | 0.5〜3.0 | **1.5** |
| `enigma13_large_lead_max_loss` | 勝勢時の勝負手損失上限（目）。jigo の 13/19 路既定と同値 | 3/4/5/6/8/10 | **8.0** |
| `enigma13_min_winrate` | 着手後の勝率フロア（打つ側視点） | 20〜50% | 0.3 |
| `enigma13_net_margin` | 外しに要求する難解さの差（0=同点でも外す） | 0.0/0.2/0.3/0.5/1.0 | 0.0 |
| `enigma13_target_score` | ヨセの目標差（目）。勝勢予算とヨセ予算の両方の基準 | 0/1/2/3/5 | 2.0 |
| `enigma13_aim_jigo` | ON で狙いを「持碁〜2目以内の負け」に差し替え（9路版 `enigma9_aim_jigo` と同一機構・spec 追記5） | bool | **false** |
| `enigma13_endgame_move` | ヨセ切替手数（AND の片側・sticky）。13路の対局長（〜120手）へスケール | 55/65/75/85/95 | **75** |
| `enigma13_unsettled_max` | ヨセ判定の未確定点上限（≒169点の10%） | 8/12/16/20/24 | **16** |
| `enigma13_locality_stddev` | **局所性（2026-08-25・spec `2026-08-25-enigma-locality-design.md`）**。own_rare（自手の意外さ）を「相手の直前手／KataGo 最善手」の2アンカー max Gaussian（σ=この値）で減衰させ、net の同点帯では最もアンカーに近い手を採る。0=OFF＝採用判断・解析条件とも従来とビット同一。 | OFF/2/2.5/3/4/5 | **0（OFF）**・推奨 **3.0** |
| `enigma13_locality_slack` | 同点帯の幅（目相当）。stddev>0 のときだけ効く。帯の中で prox 最大の手を pick し、**pick 自身が最善 net + margin 以上**のときだけ外す。slack は net 単位。勝勢時の消費モードでは loss 項が cost_weight で割引されているので、0.3 net ≒ 0.3/cost_weight 目の生損失差まで帯に入る（cap で有界）。raw 目単位の帯にする案は 19路 3run 再測時の検討項目 | 0/0.2/0.3/0.5/1.0 | 0.3 |
| `enigma13_opening_humanstyle_moves` | **序盤の HumanStyle 9段委譲（2026-09-04・ユーザー報告「13/19路の序盤 15〜25 手で珍しすぎる手を打ちすぎる」が起点）**。対局の手数がこの値未満の手番は難解の選択に入らず rank_9d（modern_style）として打つ（機構は `enigma9_opening_humanstyle_moves` と同一・難解＋も `generate_move` 非オーバーライドなので同名キーで継承）。根拠は実測 2026-09-03（13路監視対局 29 局・KataGo 再解析）: 序盤（手数<20）は E がどの候補も ≈0 で own_rare だけが順位を決め、hp<0.025 の点へ外しても相手の直後応手の実損失は 0.17 目（1目以上の失着 1%）＝騙せていない。既定 20 はその手数帯をそのまま覆う値。手数以上の手番はビット同一 | OFF/1〜30 | **20** |
| `enigma13_gamble_until_move` | **序盤の賭け罠（2026-09-17・spec `2026-09-17-enigma-gamble-design.md`）**。手数がこの値未満 × ヨセ前 × 消費モードでない（`cost_weight >= 1`）手番で、スコアリング済みの挑戦者に「`wr_after >= gamble_min_winrate`・`E − E_best >= gamble_min_delta_e`・`find_hp <= ENIGMA9_GAMBLE_MAX_FIND`(0.25)」を全部満たす手があれば net 比較・net_margin・局所性・難解＋の ΔE 床を通さず `u = ΔE − 0.5·max(0, vloss)`（`ENIGMA9_GAMBLE_COST_WEIGHT`）最大の手を打つ（純関数 `enigma9_gamble_pick`。rarity 項は資格にも順位にも使わない＝追記12 の「珍しさだけに払う外し」を避ける）。**cap は動かさない**（aim_jigo の頭打ち・通常の勝率フロアも先に効く）。窓の中は shortlist を spread +4 まで広げる（`ENIGMA9_GAMBLE_PROBE_EXTRA`・基底の安い順 7 手は互角の序盤で vloss 0.6 以下しか見ないため。難解＋で probe_extra >= 4 なら不変・基底はコールド約 +0.8 秒/手・先読み wave2 は同期しない）。0 = OFF＝採用判断・解析条件ともビット同一。難解＋も `_generate_move` を継承（同名キー）、擬態（13路）は上書きしているので対象外。**実戦校正は未実施**（成功基準は 賭け罠の回数/局・打った後の相手の実損失〈ログの lead 差分〉・勝敗を OFF と並べて読む。勝率が落ちた回数だけで判定しない）。確認はログの `Gamble: window` / `Gamble: played` 行 | OFF/20/25/30/35/40/50 | **0（OFF）**・推奨 35 |
| `enigma13_gamble_min_winrate` | 賭け罠を打ったあと相手が最善で応じた場合の勝率（子局面プローブの検証値）の下限。通常の `min_winrate` も効く＝実効は大きいほう | 25/30/35/40/45% | **0.35** |
| `enigma13_gamble_min_delta_e` | 罠とみなす E の上積み（目）。0.3 にすると発火は 2 倍強だが、払う損失に対する E の回収が落ちる（ログ再集計: 0.5 で E−vloss 平均 −0.24 → 0.3 で −0.35） | 0.3/0.5/0.7/1.0/1.5 | **0.5** |
| `enigma13_overdraft_deficit` | **捨て身の罠（2026-09-18・spec `2026-09-18-enigma-overdraft-design.md`）の最大ビハインド D（目）**。ヨセ前 × 勝勢の消費モード（`cost_weight < 1`）の手番で、通常上限 cap の外側〜`over_cap = min(lead + D, ceiling)`（`ceiling = max(cap, 1.5 × large_lead_max_loss)`）の候補を（**天井まで払っても帯に届かない大差の手番＝`lead − ceiling >= min(target, answered_max)` では窓を閉じる**＝既定ではリード 12 目未満だけが対象・実戦 3 局で 96 窓中 55 が無駄打ちだったのを修正）生 loss の帯 `(cap − 1.5, over_cap + 1.5]` から `overdraft_probes` 手だけ追加プローブし（`enigma9_overdraft_probe_picks`＝trusted を loss 等間隔・足りなければ浅い候補を visits 順）、検証済み損失が cap を超えた候補（通常の shortlist 由来で上限超えだった手も破棄せず回す。**通常の候補プールが空＝最善手以外が全部 cap の外の一本道の局面でも、窓が開いていれば早期 return せず探す**＝実局面 `004112` d=50 の G10 がこの形）のうち「`vloss <= ceiling`・`−D <= lead_after < min(target, overdraft_answered_max)`・`find_hp <= 0.25`・`lead_after + e_fooled >= overdraft_min_fooled_lead`」を全部満たす手があれば、net 比較・net_margin・局所性・難解＋の ΔE 床・**勝率フロア**を通さず `lead_after + E` 最大の手を打つ（`enigma9_overdraft_pick`）。`e_fooled`＝十分でない応手（損失 > 0.3）だけの humanSL 重みつき平均損失（`enigma9_fooled_punish`）。0 = OFF＝ビット同一。序盤の賭け罠（`cost_weight >= 1`）とは排他、擬態（13路）は対象外。確認はログの `Overdraft: window` / `Over <gtp>:` / `Overdraft: played`。**実戦校正は未実施** | OFF/1/1.5/2/2.5/3/4/5 | **0（OFF）**・推奨 2.5 |
| `enigma13_overdraft_answered_max` | 応じられた後のリードの上限（目）。帯は `[−D, min(target, これ))`。0=必ずマイナスになる手だけ／−1=1 目以上の劣勢になる手だけ／MAX(99)=目標差未満＝穏やかな手も含む（6 プローブで 2.0 回/局〈下限 2 目〉・1.1 回/局〈下限 3 目〉） | −1/0/MAX | **0** |
| `enigma13_overdraft_min_fooled_lead` | 引っかかった場合に残るリードの下限 W（目）。必ずマイナス・6 プローブで W=2: 0.82 回/局 → W=3: 0.54 回/局 | 1/2/3/5/8 | **2.0** |
| `enigma13_overdraft_probes` | 追加プローブ数 k。必ずマイナス・W=2 で k=4/6/8/12 → 0.59/0.82/1.01/1.28 回/局。1 手あたりコールド約 +0.2 秒（対象は消費モードの手番＝約 10 手番/局・先読みでは温まらない） | 4/6/8/12 | **6** |
| `enigma13_underdog_until_move` | **劣勢演出の罠（2026-11-17・spec `2026-11-17-enigma-underdog-design.md`）の窓**。対局の手数がこの値未満 × ヨセ前 × リードしている（`lead > upper`・upper = `min(target, 0)`）× 天井まで払えば帯に届く（`lead − ceiling < upper`・`ceiling = max(cap, large_lead_max_loss)`）手番で、捨て身の罠の経路を再利用して「正しく応じられたら必ず少し劣勢」の罠を探す（純関数 `enigma9_underdog_window` / `enigma9_underdog_pick`）。**消費モードかどうかは問わない**（捨て身の罠は `cost_weight < 1` だけ＝max_loss 3・target 2 だとリード 5 目以下に届かない）。追加プローブは生 loss `(lead − upper − 1.5, min(lead + D, ceiling) + 1.5]` の候補を loss 昇順に並べ **visits を問わず等間隔に** `underdog_probes` 手（`enigma9_underdog_probe_picks`。捨て身の罠の「信頼できる候補 → 浅い候補を安い順」は帯の下端に固まる＝資格のある罠の 35/45 は visits 1 で、生 loss はリード + 0.4 目を中心に散らばる）。**追加プローブで調べた候補は罠の候補にだけ回し、検証済み損失が cap の内側でも通常の net 比較・賭け罠には入れない**＝資格のある罠が無い手番は OFF と同じ候補集合で選ぶ。資格（全部 AND）＝`−D <= lead_after < upper`・`find_hp <= 0.25`・`loss <= ceiling`・`lead_after + e_fooled >= ENIGMA9_UNDERDOG_MIN_FOOLED_LEAD`(1.0)・`E − 最善手の E >= ENIGMA9_UNDERDOG_MIN_DELTA_E`(0.5)。対象は検証済み損失が cap を超えた候補に加え、**cap の内側の挑戦者**（勝率フロア未満で Drop されるはずの手も罠の候補へ回す）。資格があれば net 比較・net_margin・局所性・ΔE 床・勝率フロアを通さず `lead_after + E` 最大の手を打つ。**手数の窓の中は捨て身の罠を置き換える**（窓の外は捨て身の罠が従来どおり）。賭け罠より先に判定し、資格が無ければ賭け罠 → 通常の選択。既に劣勢（`lead <= upper`）なら開かない＝回数上限を兼ねる。0 = OFF＝ビット同一。難解＋・一致率ひかえめの序盤の研究外し（`VeilOpenEnigma*Plus`）は継承、擬態（13路）は対象外。確認はログの `Underdog: window` / `Underdog: band` / `Underdog: played`。**実戦校正は未実施** | OFF/30/40/50/60 | **0（OFF）**・目安 50 |
| `enigma13_underdog_deficit` | 正しく応じられた後に許す最大ビハインド D（目）。在庫はほぼ全部 −1 目以内なので回数はほとんど変わらない（6 プローブ・50 手まで・天井 10 で D 1.5 → 3.0: 0.94 → 0.97 回/局） | 1/1.5/2/2.5/3 | **2.0** |
| `enigma13_underdog_probes` | 追加プローブ数。発動回数はほぼ比例（実装の実測: 50 手までで 6 → 0.72 回/局・12 → 1.44 回/局）。窓の中のリードしている手番でコールド約 +1 秒/手番（6 プローブ） | 4/6/8/10/12 | **6** |
| `enigma13_min_own_hp` | 9路と同じ機構（`enigma9_min_own_hp`）。13路 26 局のログへの後段適用（反実仮想・KataGo なし）で 0.5% は 927 判断中 164 手番が変わり（93 は最善手へ）、変わった手番の平均で vloss −1.45・E −0.88、盤面監視で差し替えられた外し 24 手のうち 18 手が変わる。13路の外しは自手 hp < 0.5% が 26%（19路 38%）。**実戦校正は未実施** | OFF/0.2%/0.5%/1%/2%/5% | **0（OFF）** |

CLI: `python -m katrain_debug --sgf <13路SGF> --move N --strategy enigma13`（batch 可）。
**13路の実戦校正は未実施**（GUI 実戦ログ `[Enigma13Strategy]` と batch 3-run 平均で行う）。

## Enigma19Strategy（`ai:enigma19` / 難解（19路））

19路専用。**実装は Enigma9Strategy と共有**（`ai.py` の `Enigma19Strategy` は
`BOARD_LEN`=19 / `KEY_PREFIX`="enigma19" / `LABEL`="Enigma19" / `SETTING_DEFAULTS` を
差し替えたサブクラスで、`generate_move` はオーバーライドしない＝選択パイプライン・
二段の漏斗・同深さ検証・勝勢時の消費モード・ヨセ予算・フェイルセーフ・モジュール定数
（`ENIGMA9_*`）はすべて 9/13 路版と同一）。sticky ヨセフラグは `game._enigma19_endgame`、
ログタグは `[Enigma19Strategy]`。設計: `2026-08-10-enigma9-strategy-design.md` **追記4**。

| キー | 意味 | 候補値 | 既定 |
|---|---|---|---|
| `enigma19_max_loss` | 1手あたり損失上限（目）。悪手フィルタは13路と同じ NORMAL=5.6 だが、盤が広く挽回機会が多いので13路（1.5/天井3.0）から一段開ける。5.6 までは開けない＝「難解だが悪手ではない」帯 | 0.5〜4.0 | **2.0** |
| `enigma19_large_lead_max_loss` | 勝勢時の勝負手損失上限（目）。jigo の 13/19 路既定と同値 | 3/4/5/6/8/10 | **8.0** |
| `enigma19_min_winrate` | 着手後の勝率フロア（打つ側視点） | 20〜50% | 0.3 |
| `enigma19_net_margin` | 外しに要求する難解さの差（0=同点でも外す） | 0.0/0.2/0.3/0.5/1.0 | 0.0 |
| `enigma19_target_score` | ヨセの目標差（目）。勝勢予算とヨセ予算の両方の基準 | 0/1/2/3/5 | 2.0 |
| `enigma19_aim_jigo` | ON で狙いを「持碁〜2目以内の負け」に差し替え（9路版 `enigma9_aim_jigo` と同一機構・spec 追記5） | bool | **false** |
| `enigma19_endgame_move` | ヨセ切替手数（AND の片側・sticky）。jigo の19路ヨセ委譲既定・deception phase3 開始と同じ150 | 120/135/150/165/180 | **150** |
| `enigma19_unsettled_max` | ヨセ判定の未確定点上限（≒361点の10%） | 24/30/36/42/48 | **36** |
| `enigma19_locality_stddev` | 13路と同じ機構（own_rare の2アンカー減衰＋同点帯タイブレーク）。0=OFF＝採用判断・解析条件とも従来とビット同一。実測 19路（`tests/data/ogs.sgf` 白56手・**1run のみ**）: dist(選択手, 直前の相手手)>=4 が off 24→σ5 17 と減少方向だが `mean_ptloss` は 0.312→0.519（+0.207・run間ノイズ閾値±0.05を大きく超える）・`total_loss` も 17.45→29.08 とほぼ倍増。増加は終盤の数手番（move_num 94/100/108 付近）に集中しており、個別再現では3手番とも `Band: 1`（同点帯に対抗馬なし）で局所性タイブレーク自体は発火していない。**原因は未特定**（Band=1 は局所性が効かなかった証拠にならない＝own_rare減衰はBand=1でもnetを変える。単発runの+11.6目は想定ノイズの約4倍でOFFの2本目も未取得。3run再測=OFF最低2本まで結論しない）。**19路は方向確認のみ・未校正・要3run再測**（本タスクのスコープ外） | OFF/3/4/5/6/7 | **0（OFF）** |
| `enigma19_locality_slack` | 同上（13路と同じ意味）。slack は net 単位。勝勢時の消費モードでは loss 項が cost_weight で割引されているので、0.3 net ≒ 0.3/cost_weight 目の生損失差まで帯に入る（cap で有界）。raw 目単位の帯にする案は 19路 3run 再測時の検討項目 | 0/0.2/0.3/0.5/1.0 | 0.3 |
| `enigma19_opening_humanstyle_moves` | 13路と同じ機構（序盤 N 手を rank_9d で打つ・難解＋も継承）。19路は実戦ログ無し＝既定 20 はユーザーの体感（序盤 15〜25 手）に合わせた値で**未校正** | OFF/1〜30 | **20** |
| `enigma19_gamble_until_move` | 13路と同じ機構（`enigma13_gamble_*` 参照）。**未校正**（目安は 13路の 35 を盤の点数比でスケールした 75） | OFF/40/50/60/75/90/110 | **0（OFF）** |
| `enigma19_gamble_min_winrate` | 同上 | 25/30/35/40/45% | **0.35** |
| `enigma19_gamble_min_delta_e` | 同上 | 0.3/0.5/0.7/1.0/1.5 | **0.5** |
| `enigma19_overdraft_deficit` | 13路と同じ機構（`enigma13_overdraft_*` 参照）。**未校正**（19路は未計測。probe 1 本が重いぶん追加プローブの時間の増分は 13路より大） | OFF/1/1.5/2/2.5/3/4/5 | **0（OFF）** |
| `enigma19_overdraft_answered_max` | 同上 | −1/0/MAX | **0** |
| `enigma19_overdraft_min_fooled_lead` | 同上 | 1/2/3/5/8 | **2.0** |
| `enigma19_overdraft_probes` | 同上 | 4/6/8/12 | **6** |
| `enigma19_underdog_until_move` | 13路と同じ機構（`enigma13_underdog_*` 参照）。**未校正**（19路は未計測） | OFF/60/80/100/120 | **0（OFF）**・目安 100 |
| `enigma19_underdog_deficit` | 同上 | 1/1.5/2/2.5/3 | **2.0** |
| `enigma19_underdog_probes` | 同上 | 4/6/8/10/12 | **6** |
| `enigma19_min_own_hp` | 9路と同じ機構（`enigma9_min_own_hp`）。ユーザーローカル config は 1% | OFF/0.2%/0.5%/1%/2%/5% | **0（OFF）** |

CLI: `python -m katrain_debug --sgf <19路SGF> --move N --strategy enigma19`（batch 可）。
**19路の実戦校正は未実施**（GUI 実戦ログ `[Enigma19Strategy]` と batch 3-run 平均で行う）。

## EnigmaPlusMixin＝難解＋（`ai:enigma9plus` / `ai:enigma13plus` / `ai:enigma19plus`）

9/13/19路それぞれ専用。**基底の難解に `EnigmaPlusMixin` を先置きしたサブクラス**（`Enigma9PlusStrategy` /
`Enigma13PlusStrategy` / `Enigma19PlusStrategy`。設定キー接頭辞 `enigma9plus_` / `enigma13plus_` / `enigma19plus_`、
sticky ヨセフラグ `game._enigma{9,13,19}plus_endgame`）で `generate_move` は非オーバーライド。差分は2つ。
(1) **罠探索の拡張** `_shortlist`＝プローブする挑戦者を安い順 7 手＋高い帯から等間隔に `probe_extra` 手
（追記12-2・先読み wave2 も同期）。(2) **ΔE 床** `_filter_challengers`＝スコアリング済みの挑戦者を選択関数に渡す前に
「E − 最善手の E >= `min_delta_e`」または「vloss <= `cheap_loss`」に絞る（純関数
`enigma9_delta_e_filter`・落とした候補は `DeltaE filter: dropped …` ログ）。既存の難解 9/13/19 路は
基底フックが no-op でビット同一。設計と実測: `2026-08-10-enigma9-strategy-design.md` **追記12**
（2026-09-02。13路7局154手番で E は較正済み〈実損失 ≈ 1.06×E〉、ΔE<0.2 の外し 20 手が 29.6 目を
払って realized gain −0.52＝rarity だけで払った外し。ログ再適用で 200 外し中 37 手が変わり、払う
vloss 210→180 目・予測 E 265→268）。sticky ヨセフラグは `game._enigma13plus_endgame`。

### 罠探索の拡張と ΔE 床（probe_extra / min_delta_e / cheap_loss）

難解には**改良版「難解＋」`ai:enigma9plus` / `ai:enigma13plus` / `ai:enigma19plus`**がある（2026-09-02・spec 追記12〜12-3。
実装は `EnigmaPlusMixin` を基底の難解に先置きしたサブクラス）。差分は2つ。(1) **罠探索の拡張**＝子局面プローブの挑戦者を「安い順 7 手」
＋「残りの候補から loss の範囲で等間隔に `probe_extra`(4) 手」にする（`_shortlist`・spec 追記12-2。従来は cap 5 目の
手番でも 2 目より高い手を調べておらず、E>=2 の罠は高い帯に多い＝vloss<0.3 で 6%・4目超で 21%。代金の上限は
不変。先読み wave2 も同じ規則で温めるので即着手は保たれる）。(2) **ΔE 床**＝挑戦者を選択関数に渡す前に
「E − 最善手の E >= `min_delta_e`(0.2) または vloss <= `cheap_loss`(0.3)」に絞る（`_filter_challengers`）。
どちらも基底は no-op＝既存の難解 9/13/19 路はビット同一。起点は 13路7局の実測: E は較正済み（実損失 ≈ 1.06×E）だが、
`net = E + rarity − cost_weight·vloss` の rarity 項と消費モードの cost_weight の組合せで
「最善手より E の低い手を珍しさだけで 3〜7 目払って打つ」外しが 200 手中 20 手・29.6 目あった
（realized gain −0.52 目。ΔE>=0.2 側は +0.79 目）。`cheap_loss` の免除は序盤の安い定跡外し（E が全候補
0.05 前後）を残すため。変わらない手番はビット同一なのでシャッフルは起きない。`min_delta_e` 0 で
難解と同一。13路は実対局 難解13局 vs 難解＋14局（後半15局は交互）で 相手の実損失/手 2.25→3.23（+1.0・z 1.9〜2.7）・>=2目の失着 41%→54%・vloss/手 0.93→0.85・E/手 1.66→1.84（z 0.7＝有意でない）＝**同じ代金で相手の実損失が約 1 目/手増える**を約 2σ で確認（spec 追記12-5）。9路は交互 6 vs 5 局で利点なし（追記12-4）。
9/19 路版は同じ既定値で展開＝**未校正**（追記12-3）。

### 難解＋だけの設定（一覧）

| キー | 意味 | 候補値 | 既定 |
|---|---|---|---|
| `enigma13plus_min_delta_e` | 外しに要求する E の上積み（目）＝選択手の E − 最善手の E の下限。**0（OFF）で難解（13路）と同一挙動** | OFF/0.1/0.2/0.3/0.5 | **0.2** |
| `enigma13plus_cheap_loss` | この検証済み損失以下の外しは床を免除（序盤の定跡外し・最善手より良い手を残す）。大きくすると難解（13路）に近づく | 0/0.2/0.3/0.5/1.0 | **0.3** |
| `enigma13plus_probe_extra` | **罠探索の拡張**（spec 追記12-2）。子局面プローブの挑戦者を「安い順 7 手」＋「残りの admissible 候補から loss の範囲で等間隔にこの本数」にする（`_shortlist` → `enigma9_shortlist_spread`）。従来は cap 5 目の手番でも 2 目より高い手を調べておらず（118手番で最大 loss/cap 中央値 0.38）、E>=2 の罠は高い帯に多い（vloss<0.3 で 6%・4目超で 21%）。代金の上限は不変＝同じ予算でより大きい罠を net 比較に乗せる。**先読み wave2 も同じ規則で温める**（`_ponder_wave2_targets`・cap は予測局面の root lead から消費モードの式で近似）ので的中時の即着手は保たれる。コールド実測 **+0.8 秒/手**（katrain_debug 13路 1.2→2.0 秒。先読み的中時は乗らない）。重ければ 2。0 で従来の 8 手 | 0/2/4/6/8 | **4** |
| `enigma*plus_near_margin` | **点差の許容**（2026-12-17・spec `2026-12-17-enigma-best-reduction-design.md`）。最善手が net 競争に勝った手番（ヨセ前）で、ΔE 床を通った挑戦者のうち net >= 最善手の net − この値・E >= 最善手の E・find_hp <= 最善手の find_hp をすべて満たす手の net 最大（同点は損の小さい手）へ替える（`enigma9_near_pick`・ログ `Near: played …`・`ring_decision.kind="near"`）。cap・勝率フロアは通過済み。損の上限は無い＝勝勢の消費モードでは net 1 点が 1/cost_weight 目に相当。直近 14 局のログで同じ手番だけ見た上限は 0.5 で 1 局 1.3〜1.4 手・1.0 で 1.9〜2.6 手。0 = OFF＝ビット同一。**未校正** | OFF/0.2/0.3/0.5/1.0 | **0（OFF）** |
| `enigma*plus_close_cost_weight` | **接戦の損の重み**（同 spec）。ヨセ前の手番で net の損失項の重みを min(cost_weight, この値) に下げる（ログ `Close price: cost_weight a -> b`）。`cost_weight` 自体は賭け罠（>= 1.0）・捨て身の罠（< 1.0）の窓の判定に使うので変えない。min なので重みが この値〜1.0 の消費モードの帯も下がる。根拠は 13路 18 局の反実仮想（`calibration-data/enigma-deep/`・max_loss 3.0）: 0.5 で接戦の外し 3.0→4.7 回/局・相手の損 +2.0 目・自分の損 +3.1 目、0.7 で +1.2 / +1.8。1.0 = OFF＝ビット同一。**未校正**（19路は未測定） | OFF(1.0)/0.8/0.7/0.5/0.3 | **1.0（OFF）** |
| `enigma*plus_opening_natural_loss` / `_mid_natural_loss` / `_yose_natural_loss` | **自然な手への差し替え**（2026-12-18・spec `2026-12-17-enigma-best-reduction-design.md` §7）。最善手を打つ手番のうち失う罠が無い手番だけ、検証済みの損がこの値以内の自然な手へ替える（`enigma9_natural_pick`・ログ `Natural:`・`ring_decision.kind="natural"`）。序盤＝9段委譲が最善手を選んだ手番（humanPolicy 最大の手。最善手の humanPolicy が 70% 以上〈定数 `ENIGMA9_NATURAL_FORCED_HP`〉なら替えない＝中盤・ヨセ・勝勢の差し替えも同じ。`opening_humanstyle_moves` 0 なら不発）、中盤・ヨセ＝net 比べで最善手が勝ち点差の許容でも替わらなかった手番で「最善手の E < 0.5」か「E が最善手以上かつ find_hp が最善手以下」（E − 損 の最大。**ΔE 床を通す前**のエントリから選ぶ）。0 = OFF＝ビット同一・追加クエリ 0 本。 | OFF/0.3/0.5/1.0/1.5 | **0（OFF）**（ローカル13路＋・19路＋は序盤 1.0・中盤とヨセ 1.5＝第3世代 Task C で中盤・ヨセを ON） |
| `enigma*plus_natural_min_hp` | 上の 3 つで替える先に要る 9段 humanPolicy の下限（共通） | 3/5/10/20% | **0.1** |
| `enigma*plus_winning_natural_lead` / `_winning_natural_loss` | **勝勢の差し替え**（2026-12-19・spec 同 §8）。リードが前者以上の手番では「失う罠が無い」条件を外し、net 比べで勝った最善手が罠でも、検証済みの損が後者以内・9段 `natural_min_hp` 以上の手へ替える（`_winning_natural` → `enigma9_natural_pick(trap_e=inf)`・選ぶのは E − 損 の最大・ログ `Natural: … (mid winning` / `(yose winning`）。中盤・ヨセの両方・`mid/yose_natural_loss` が OFF でも働く。ヨセの損は cap（<= max_loss）でも頭打ち。**終局レポート引き下げ ON のとき**（2026-12-21 第2世代 Task 1）は、最善手が罠（E >= 0.5）なら替える先を E >= 0.7 × 最善手・find_hp <= max(0.35, 最善手 + 0.05) に絞る（`enigma_report_keep_trap`・OFF はビット同一）。13路はクラス属性 `TRAP_KEEP`（`ENIGMA_REPORT_TRAP_KEEP_13`・2026-12-21 緩和）で E >= 0.5 × min(最善手, 2.5)・find_hp <= min(0.50, max(0.45, 最善手 + 0.05))、または E >= 0.30 かつ find_hp <= 0.25 の手も残す。リード 0 = OFF＝ビット同一。 | OFF/5/7/10/15/20・0.5/1/1.5/2/3 | **0（OFF）・2.0**（ローカル13路＋・19路＋はリード 10） |
| `enigma9plus_target_accuracy` / `_surplus_trap_max_loss` / `_forced_hp_guard`・`enigma9plus_opening_deficit_*` | **9路＋の終局レポート引き下げと序盤の劣勢**（2026-12-22・spec `2026-12-22-enigma9-v3-design.md`・意味は下の 13/19路と同じ）。9路だけの定数: 確保ライン `ENIGMA_REPORT_SURPLUS_RESERVE_9` 3.0（正確度が目標を上回る間 `LOW_RESERVE_9` 1.0）・罠の条件 `ENIGMA_REPORT_TRAP_KEEP_9`（`pay_margin` 0.3）・劣勢の外しの上限 `ENIGMA_REPORT_BEHIND_MAX_LOSS_9` 1.0・研究外しを残す手数 `ENIGMA_REPORT_OWN_RARE_UNTIL_9` 6・読み直し `ENIGMA_REPORT_CONFIRM_*_9`（1000v・0.7 目・3 回）・最後の差し替え `ENIGMA_REPORT_LAST_RESORT_9`・ヨセ判定 `ENIGMA_REPORT_UNSETTLED_ABS_9` 0.9（`enigma9plus_unsettled_max` はこの数え方の点数になる）。3 キーが全部 OFF なら従来とビット同一（`tests/test_ai_enigma9_v3.py`） | 13路と同じ形 | **0 / 0.0 / 0.7（OFF）** |
| `enigma{13,19}plus_opening_deficit_until_move` / `_stop` / `_limit` | **序盤の劣勢**（2026-12-19・**13路＋は 2026-12-20**・9路＋は 1 つ上の行・共通部分 `EnigmaDeficitMixin`・下の数値は断りが無ければ 19路・spec `2026-12-19-enigma-opening-deficit-design.md`）。手数 4〜until_move 未満でリード > −stop の手番に、9段 humanPolicy 上位 10 手を検証し、損 0.3〜15 目（2026-12-20 に 6 から・spec §7。**13路は 8 目まで**＝`DEFICIT_MAX_LOSS`・`ENIGMA_DEFICIT_MAX_LOSS_13`）・打った後のリード >= −limit・hp 10% 以上（損 6 目以下なら 5% 以上でも受けが難しく E が損に見合えば可）の手から 損 + 0.5×E 最大を打つ（`_opening_deficit_move` → `enigma_deficit_pick`・ログ `Deficit:`・`ring_decision.kind="deficit"`）。**9段委譲より前**・罠や net 比べより先に判定する。最善手の hp 70% 以上・最善手の E >= 2.0（2026-12-20 に 1.0 から・ユーザーの決定）は見送り、最善手の hp 50% 以上なら 15% 未満の手へは替えない（歯止め）。**リードの多さでは止めない**（ユーザーの決定）。`min_winrate` は見ない。0 = OFF＝ビット同一・追加クエリ 0 本。相手が序盤に大きく損をした碁では劣勢に届かない。**最善手の差し替え（spec §8・2026-12-20・追加クエリ 0 本）**: 窓の中で結局最善手を打つ出口（外す候補なし・net 比べで最善手の勝ち）だけ、同じ手番で検証済みの自然な手（hp 10% 以上・最善手が 50% 以上なら 15% 以上）へ替える（`_deficit_swap` → `enigma_deficit_swap_pick`・ログ `Deficit swap:`・`ring_decision.kind="natural"`）。条件は「損 0.3 目未満で、E − 損 >= 最善手の E、または最善手の E < 0.5 で E の下がりが 0.2 以内」か「最善手もその手も E >= 2.0・find <= 0.25・E が最善手の 0.7 倍以上・損 2 目まで（リード 15 目以上なら 10 目まで・13路は 8 目まで＝定数 `ENIGMA_DEFICIT_SWAP_*`）」。最善手の hp 70% 以上は替えない。**終局レポート引き下げ ON のときだけ（第2世代 Task 3・2026-12-21・設定キーは増やさない）**: (1) 劣勢演出の罠（`underdog_until_move`）の窓が開いている手番は、序盤の劣勢を罠の後へ回す（`_defer_opening_deficit_for_underdog`＝束 ON・序盤の劣勢の窓の中・9段委譲の窓の外・ヨセ前・持碁狙いでない・リードが stop より上・`enigma9_underdog_window` が開く、の全部）。罠を打たなかった手番と候補が空の手番で `_opening_deficit_move` を呼び、親 humanSL と子局面はその手番のキャッシュを使う。(2) `enigma_deficit_pick(hard_mode=True)`: 最善手の E が [1.0, 2.0) なら E >= 0.70 × 最善手かつ find <= max(0.35, 最善手 + 0.05) の手だけ、find >= 0.50 の手は E >= 1.5 のときだけ、順位は 損 × (1 − 0.70 × find) + 0.90 × E（定数 `ENIGMA_DEFICIT_REPORT_*`）。(3) 最善手の hp が 50% 以上の手番は hp 15% 未満の手を読まない（必ず外す手のプローブを省く）。劣勢演出の罠は 13路 15 手すべて・19路 7 手中 5 手が hp 10% 未満（13路は床 0.1% ぎりぎりを 7 手）→ **束 ON のときだけ**、劣勢演出の罠の追加プローブと選択に hp >= `ENIGMA_REPORT_UNDERDOG_MIN_HP`(0.01) を課し、順位に擬装自然度 0.45 × min(1, hp / 0.20) を足す（2026-12-21・Gemini 案・設定キーは増やさない・`enigma9_underdog_probe_picks(hp_of, min_hp)` / `enigma9_underdog_pick(min_own_hp, nat_w)`・`Underdog: played` の行に own_hp）。資格の無い手番は後へ回した序盤の劣勢が受ける。spec §9.5〜9.6 | OFF/30/40/50/60/80/110（13路は OFF/20/30/40/50/60）・1〜5/8/10/15/20/25・2〜6/8/10/15/20/25 | **0（OFF）・3.0・5.0**（ユーザー設定は 19路 110・25・25／13路 50・10・10） |
| `enigma13plus_yose_behind_max_loss` | **負けているヨセの損の上限**（2026-12-23・**13路＋だけ**・spec `2026-12-23-enigma13-target-2850-design.md`）。ヨセでリードが 0 目未満の手番だけ、外す手の損の上限を min(元の上限, この値) にする（`_behind_cap(in_yose=True)`・ログ `Behind cap:`）。リードしているヨセとヨセ前は変えない。上限は打つ前の読みに掛かるので、読みのぶれで後から 1 目以上の損に見える手がまれに残る（48 局で 4 手）。0 = OFF＝従来と同じ | OFF/0.3/0.5/1.0/1.5 | **0（OFF）**・推奨 0.5 |
| `enigma19plus_opening_fast_moves` | **序盤を速く打つ**（2026-12-20・**19路＋だけ**・spec `2026-12-20-enigma-opening-fast-design.md`・判定と探索数の定数は `katrain/core/opening_fast.py`）。`手数 + root の置き石 < N` かつ 9段に任せる手番（`手数 < opening_humanstyle_moves`）だけ、通常解析 2500→`fast_visits` 200・Stage1 2500→8（ownership なし）・Stage2 2500→200・子局面の検証 500→150 visits に減らす（`_opening_fast`・`HumanStyleStrategy.stage_visits`・`Game._opening_fast_applies`）。減らした通常解析は AI の着手後にエンジンが空いたら元へ戻す（`_opening_backfill_worker`・監視中の 12 手目以降は罠の先読みが考慮時間を使うので最後の 1〜2 局面は遅れる）。自己対局ハーネスも同じ設定を読む＝ON の間は 19路の序盤の着手決定が減った探索になる。0 = OFF＝解析条件は従来と同一。`opening_humanstyle_moves` より大きい値は効かない | OFF/6/8/10/12/16/20/30 | **0（OFF）**（ユーザー設定は 12） |
| `enigma{13,19}plus_target_accuracy` / `_surplus_trap_max_loss` / `_forced_hp_guard` | **終局レポート引き下げ**（**13路＋・19路＋共通**・`EnigmaDeficitMixin.REPORT_DEFAULTS`・既定値 `0 / 0.0 / 0.7` で従来とビット同一）。`target_accuracy`: `enigma_live_report` で `game_report` と同一の式により正確度（評点）を追跡し、目標超の間だけ分母希釈を超える損 3.5 目以上の自然な強い罠を優先。`surplus_trap_max_loss`: 余剰リード（確保ライン `SURPLUS_RESERVE`＝**13路 `6.0` / 19路 `10.0`**）超（ヨセ含む）で残りリード `>= SURPLUS_RESERVE`（ヨセは `>= target` も）を守って許可する罠の最大損。`forced_hp_guard`: 無条件で見送る最善手 `own_hp` 上限（`[0.70, forced_hp_guard)` では `find <= 0.35`, `E >= max(0.8, 0.75 * min(best_E, 4.0))`, `own_hp >= 10%`〈局所 `prox >= 0.5` は 6%〉のみ許可。第2世代で出口は `0.75 * best_E`＝頭打ちなし・序盤の劣勢 `enigma_deficit_pick` は従来どおり）。いずれか ON で自然さの床の選択前適用・枠補充・0 visit の 9段候補注入（最大 4 手・余剰リードの罠が使えて余剰 >= 6 目なら 6 手）・同手番キャッシュ・最善手への `own_rare` 加点停止・ΔE 床の絶対罠免除（`E >= 2.0, find <= 0.25`）・`0.5 <= best_E < 2.0` 橋渡し・終局帯の微損入れ替え（`visits >= ENIGMA_REPORT_TERMINAL_MIN_VISITS = 10`, `<= 0.10` / 接戦 `<= 0.05`）を有効化。設定画面の `aihelptips:enigma{13,19}plus` に標準／さらに下げたい場合の推奨値を記載。**第2世代 Task 1（2026-12-21・spec `2026-12-21-enigma-plus-v2-core-logic-design.md` 改修3/4・§7）**: (a) 罠を壊さない＝出口の全分岐で、最善手の E >= 0.5 なら差し替え先 E >= `ENIGMA_REPORT_SURPLUS_E_RATIO` 0.70 × best_E（頭打ちなし）、0.5 未満なら E >= best_E − 0.2 かつ find_hp <= `ENIGMA_REPORT_EASY_FIND` 0.50。非人間的な最善手の救済も最善手が罠なら E >= max(1.2〈best_E >= 2〉/0.5, 0.7 × best_E)・find <= 0.35。(b) 余剰リードの上限 `enigma_surplus_cap` = min(天井, max(`SURPLUS_MIN_CAP` 2.5, 余剰 × 割合), 余剰)・割合 `SURPLUS_RATE` 0.65 / ヨセ `SURPLUS_YOSE_RATE` 0.55（旧 0.35 / 0.30・下限 2.0）・天井は surplus_trap_max_loss、余剰 × `SURPLUS_DYN_SHARE` 0.25 が超えれば最大 `SURPLUS_DYN_MULT` 1.5 倍。(c) 生 loss が cap の外〜surplus_cap + `SURPLUS_PROBE_MARGIN` 1.0 の手を `enigma_surplus_probe_picks` で最大 `SURPLUS_PROBES` 4 手追加で読み（9段 hp >= 5%・hp 上位半分＋loss 等間隔）、出口の在庫（verified_all）にだけ入れる（ログ `Surplus:` / `Reserve … surplus probe`）。**13路だけの緩和（2026-12-21・Gemini 案・設定キーは増やさない）**: `Enigma13PlusStrategy.TRAP_KEEP = ENIGMA_REPORT_TRAP_KEEP_13` で、出口の全分岐（橋渡し・救済・半強制帯・余剰）の要求 E を 0.5 × min(best_E, 2.5)（<= 1.25）、余剰リードの罠と救済〈best_E >= 2〉の下限を 1.0、受けやすい手の禁止を最善手が罠の手番にも掛ける（find <= max(0.50, 最善手の find)＝最善手が find > 0.5 の手番はそれより受けにくい手まで許す）。19路は当初 `ENIGMA_REPORT_TRAP_KEEP`（Task 1 の値）のまま（extend-stock-19 の 251 手が一致）だったが、Task 2 の再計測の後に**19路にも一段厳しい天井を入れた**（2026-12-21・Gemini 案・`Enigma19PlusStrategy.TRAP_KEEP = ENIGMA_REPORT_TRAP_KEEP_19`）: 要求 E = 0.6 × min(best_E, 3.0)（<= 1.8）・半強制帯 max(0.8, 0.65 × min(best_E, 3.0))・下限 1.0、受けやすい手の禁止は最善手が罠の手番にも掛け、勝勢の差し替えの find 上限は min(0.50, max(0.40, 最善手 + 0.05))、絶対救済は E >= 0.80 かつ find <= 0.20。**第2世代 Task 2（2026-12-21・spec 同 §8・設定キーは増やさない）**: 束が ON のとき、通常の外しの net を `enigma9_deceptive_natural_score` で計算する＝挑戦者の own_rare（9段 hp が低いほど最大 +1.0）を擬装自然度 `ENIGMA_REPORT_W_DECEPTIVE_NAT` 0.45 × prox × 受けやすさの減衰（find_hp <= `ENIGMA_REPORT_FIND_GATE_START` 0.50 は 1・0.85 で 0） × min(1, own_hp / `ENIGMA_REPORT_NAT_HP_REF` 0.20) に替え（最善手とヨセは 0）、reply_rare を E < `ENIGMA_REPORT_REPLY_RARE_E_REF` 1.0 の手で E 倍（下限 `ENIGMA_REPORT_REPLY_RARE_MIN_SCALE` 0.25 倍・最善手にも掛かる）に減らす。ログ `Score` 行は `(w_own=0.0)` と末尾 `w_nat=`。盤面監視の罠の輪（Report fallback / Near / Natural / Deviate / Deficit swap の 5 か所・`_ring_trap`）は、ON のとき 「ΔE >= 0.5 かつ find_hp < `ENIGMA_REPORT_RING_EASY_FIND` 0.50」または「E >= 2.0 かつ find_hp <= 0.25」（`enigma_report_ring_trap`）。OFF はどちらもビット同一。**第3世代 Task A（2026-12-21・spec `2026-12-21-enigma-plus-v3-competitive-lowering-design.md` §4.2・§4.3・設定キーは増やさない・束 OFF はビット同一）**: (a) 余剰リードの割合 `SURPLUS_RATE` 0.65→**0.75**・ヨセ `SURPLUS_YOSE_RATE` 0.55→**0.70**、追加プローブ `SURPLUS_PROBES` 4→**6**、余剰の罠の特例下限と追加プローブの hp 下限 `SURPLUS_HARD_HP` 0.05→**0.025**（橋渡しは旧値のまま `ENIGMA_REPORT_BRIDGE_HARD_HP` 0.05）。(b) 正確度が目標に届いていない手番（need_acc_drop・持碁狙いでない）は確保ラインを **13路 1.5 / 19路 2.5**（`ENIGMA_REPORT_SURPLUS_LOW_RESERVE{_13,}`・クラス属性 `SURPLUS_LOW_RESERVE`・`_effective_surplus_reserve`）に下げ、出口・`enigma_surplus_cap`・注入の広げ方の 3 か所が同じ値を使う。同じ条件のヨセは着手後リードの下限を min(target, **1.0**)（`ENIGMA_REPORT_YOSE_LOW_TARGET`）に下げる。(c) 出口に分岐 **(1b)**: 余剰リードの範囲（loss <= surplus_cap・残りリード >= 確保ライン）で、大罠（E >= min_surplus_e）が無くても hp >= **4%**（find <= 0.25 なら 2.5%）・find <= max(**0.45**〈半強制帯 **0.40**〉, min(0.5, 最善手の find)) の手を許す（罠を壊さない条件と受けやすい手の禁止は全分岐共通）。(d) 半強制帯 `[0.70, forced_hp_guard)` を緩めた: hp `SEMI_FORCED_MIN_HP` 0.10→**0.03**（局所 `LOCAL_HP` 0.06→**0.02**）・find `SEMI_FORCED_MAX_FIND` 0.35→**0.45**・最小 E `SEMI_FORCED_MIN_E` 0.8→**0.4**、**最善手が罠でない（E < 0.5）手番は最小 E なし**（出口と `enigma_deficit_pick` の両方）。非人間的な最善手の救済の find 上限は旧値のまま（`ENIGMA_REPORT_RESCUE_MAX_FIND` 0.35＝spec の範囲外へ漏らさない）。(e) 束 ON の歯止めを `forced_hp_guard` に統一（序盤の 9段委譲の自然な手 `_opening_natural_move` と中盤・ヨセ・勝勢の自然な手。OFF は `ENIGMA9_NATURAL_FORCED_HP` 0.70 のまま）し、束 ON の自然な手への差し替えは受けやすい手（find > max(0.5, 最善手の find)）へ替えない（`enigma9_natural_pick` は最善手が罠でない手番で find を見ないため・spec にない追加）。**第3世代 Task B（2026-12-21・spec 同 §4.1・設定キーは増やさない・束 OFF はビット同一）**: (a) 束 ON・ヨセ前（sticky フラグも手数 endgame_move も）・持碁狙いでない手番で、正確度が目標に届いていない（`_accuracy_state`＝`_generate_move` と同じ need_acc_drop・手番ごとに 1 回だけ集計）かリードが target_score を超えている間は、序盤の劣勢と劣勢演出の罠の窓を設定の手数の後も開け続ける（`_window_extended`・延長区間）。延長区間の序盤の劣勢は stop を min(stop, `ENIGMA_DEFICIT_EXTEND_STOP` **2.0**)・limit を min(limit, `ENIGMA_DEFICIT_EXTEND_LIMIT` **3.0**) に絞る（ログ `Deficit: extended past move …`）。劣勢演出の罠は実効の窓を depth + 1 にする（ログ `Underdog: window extended past move …`・後へ回す判定 `_defer_opening_deficit_for_underdog` も同じ延長）。(b) `enigma_deficit_pick(hard_mode=True)` の hp の下限: 通常 `ENIGMA_DEFICIT_REPORT_MIN_HP` 0.10→**0.04**・難しい手 `_REPORT_HARD_MIN_HP` 0.05→**0.025**（損の上限は 6 目→引数の max_loss＝19路 15・13路 8、E の比 `_REPORT_HARD_E_RATIO` 0.30→**0.20**）・最善手が本命（hp >= 50%）の手番 `_REPORT_CLEAR_MIN_HP` 0.15→**0.04**（半強制帯は 0.03）。事前抽出（読む候補）も同じ下限。**第3世代 Task C（2026-12-21・spec 同 §6）**: 劣勢演出の罠の追加プローブ数の候補に 10 を足した（`_ENIGMA_UNDERDOG_PROBES` = 4/6/8/10/12・共通リスト）。ローカル設定を spec §4.4 の組に変えた（バックアップ `~/.katrain/config.json.bak-20261221-pre-v3c`）: 13路＋ `max_loss` 1.5→6.0・`close_cost_weight` 1.0→0.5・`near_margin` 0→0.5・`mid_natural_loss` / `yose_natural_loss` 0→1.5・`natural_min_hp` 0.10→0.05・`underdog_deficit` 2.0→3.0・`underdog_probes` 6→10・束 50/8/0.9→45/10/0.95、19路＋ `close_cost_weight`→0.5・`near_margin`→0.5・`mid/yose_natural_loss`→1.5・`natural_min_hp`→0.05・束 50/12/0.9→45/15/0.95。 | OFF/35/40/45/50/55/60・13路 OFF/4/6/8/10/12/15・19路 OFF/6/8/10/12/15・70/80/85/90/93/95% | **0 / 0.0 / 0.7**（ユーザー設定は 13路 `45 / 10.0 / 0.95`・19路 `45 / 15.0 / 0.95`＝第3世代 Task C。前は 13路 `50 / 8.0 / 0.9`・19路 `50 / 12.0 / 0.9`） |
| （定数）`TRAPS_WHEN_BEHIND` | **劣勢でも罠と外しを続ける**（2026-12-19・ユーザーの決定・**19路＋と 13路＋〈2026-12-20〉だけ True**。`opening_deficit` が OFF でも働く）。root 勝率 50% 未満の手番は `min_winrate` を 0 とみなし（`_winrate_floor`）、負けているヨセも予算を max_loss にして net 比べを続ける。従来は約 3 目以上の劣勢と負けているヨセで候補が全部落ち、最善手だけになっていた（リード −5〜−2.5 の最善手率 93%→57%・序盤の劣勢の窓の中は 40〜50%）。払いすぎは net と max_loss が止める | — | — |
| 他22項目（`enigma*plus_max_loss` 〜 `enigma*plus_opening_humanstyle_moves`・序盤の賭け罠 `enigma*plus_gamble_*` の 3 項目と捨て身の罠 `enigma*plus_overdraft_*` の 4 項目・劣勢演出の罠 `enigma*plus_underdog_*` の 3 項目・自然さの床 `enigma*plus_min_own_hp` を含む） | 基底の難解（同じ盤）の同名項目と同じ意味・同じ候補値・同じ既定（テスト `test_base_options_are_shared_with_the_base_strategy` で固定）。例外は `enigma13plus_max_loss` / `enigma19plus_max_loss` の候補値で、基底の候補値の後に 4/6・6/8/10 を足してある（第3世代 Task A・既定は基底と同じ）。ユーザーローカル config は基底の現在値を写してある（9路: max_loss 1.6・large 6.0・min_wr 0.25・target 0.2・aim_jigo true / 13路: max_loss 1.6・target 1.5 / 19路: max_loss 2.6・endgame 180・locality 3.0。2026-12-17 時点の 19路＋は max_loss 8.0・large 14.0・locality 4.0 で、自然さの床 min_own_hp 0.01 を ON にした。第3世代 Task C で 13路＋ max_loss 6.0・19路＋ 10.0 ほか＝終局レポート引き下げの行） | — | — |

モジュール定数: `ENIGMA9_MIN_DELTA_E=0.2` / `ENIGMA9_CHEAP_LOSS=0.3` / `ENIGMA9_PROBE_EXTRA=4`。
CLI: `python -m katrain_debug --sgf <SGF> --move N --strategy enigma9plus|enigma13plus|enigma19plus`。
**実対局での realized 再計測は未実施**（測り方は追記12 実測1＝ログの lead 差分・KataGo 不要）。

### 最善手を減らす 2 オプション（near_margin / close_cost_weight）

難解＋（9/13/19路）には**最善手を減らす 2 オプション**（2026-12-17・どちらも既定 OFF＝ビット同一・`EnigmaPlusMixin` のフック＝基底の難解・擬態・一致率ひかえめは対象外・spec `2026-12-17-enigma-best-reduction-design.md`）がある。(1) **点差の許容** `<prefix>_near_margin`: 最善手が net 競争に勝った手番（ヨセ前）で、ΔE 床を通った挑戦者のうち net >= 最善手 − margin・E >= 最善手・find_hp <= 最善手（受けが易しくならない）の net 最大へ替える（`enigma9_near_pick`・ログ `Near:`）。(2) **接戦の損の重み** `<prefix>_close_cost_weight`: ヨセ前の net の損失項の重みを min(cost_weight, price) に下げる（ログ `Close price:`）。`cost_weight` 自体は賭け罠・捨て身の罠の窓の判定に使うので変えない＝net の計算だけに効かせる。

### 自然な手への差し替え（*_natural_loss）

難解＋にはさらに**自然な手への差し替え**（2026-12-18・既定 OFF・同 spec §7・`<prefix>_{opening,mid,yose}_natural_loss` と `natural_min_hp`）がある。「最のほかに感があれば感を打つ」案は、実戦ログで最善手自体が受けにくい罠（正しい受けの見つけやすさ 12%/7% → 感なら 34%/40%）だったので、**失う罠が無い手番だけ**に絞った。落とし穴: (1) 中盤・ヨセは **ΔE 床を通す前の `all_scored`** から選ぶ（床の後だと安い自然な手がほぼ全部落ちていて在庫が消える）。(2) 序盤は生の損だけで替えない（浅い候補の生の損は楽観側に外れる＝実例 1.02 → 検証 4.10）ので、最善手と同じ深さの子局面で検証する。(3) 最善手以外が 1 目以内に無いプールが空の手番（7.7 手/局）は下げられない床。(4) 最初の版（下限 5%）は、序盤に 9段がほぼ必ず打つ手（70% 以上）を 10% 前後の手へ替える不自然な手抜きが 1 局 0.4〜0.7 回混ざった＝替える先の下限だけでは防げない（下限 10% でも半分残る）ので、最善手側の歯止め `ENIGMA9_NATURAL_FORCED_HP`（0.70・最初は序盤だけ、2026-12-19 から中盤・ヨセ・勝勢にも）を足し、下限の既定を 10% にした。

### 勝勢の差し替え（winning_natural_*）

**勝勢の差し替え**（2026-12-19・同 spec §8・`<prefix>_winning_natural_lead` / `_loss`・既定 OFF）: リードが設定値以上なら「失う罠が無い」条件を外し、最善手が罠でも自然な手へ替える。勝勢で net 比べに勝つ最善手は 9 割以上が罠（E>=0.5）なので、`mid_natural_loss` を勝勢で ON にするだけではほぼ発動しない（0.2 手/局以下）＝条件を外すことが本体。19路は 10 目以上の手番が多く（実戦 46/77 手番）在庫が 4 倍で、1 回 −1.26 手・罠は減らず・4 手番で約 −2.0 目（spec §9・ローカルの19路＋も 10 目・2 目・序盤 1.0 で ON）。

### 序盤の劣勢（opening_deficit_*）と最善手の差し替え

13路＋と19路＋だけに**序盤の劣勢**（`opening_deficit_*`・既定 OFF・共通部分は `EnigmaDeficitMixin`・spec `2026-12-19-enigma-opening-deficit-design.md`）がある＝4〜49 手に
9段も打つ損な手（1 手 15 目まで・13路は 8 目まで。同 spec §7・§9）をわざと選び、たまに劣勢の碁を作る（19路 24 対で 2 目以上の劣勢 2→10 局・勝敗は 24 勝 0 敗のまま。13路 24 対で 1→11 局・23 勝 1 敗・最善手一致率 49→44%）。
上限は 19路 110 手・25 目（同 spec §6）、13路 50 手・10 目（§9）まで広げられる。相手が序盤に大きく損をした碁では劣勢に届かない。
窓の中で結局最善手を打つ手番は、受けにくさがほぼ変わらない自然な手があればそちらを打つ（`_deficit_swap`・同 spec §8。1 局 1〜2 回）。
受けやすい損な手を優先して劣勢を作る案は、難解＋の思想に反するとしてユーザーが却下（再提案しない）。
19路で窓（110 手）の後も 20 目以上リードの間は続ける案は、計測のうえ**保留（未実装）**＝最善手の一致率を下げる取り組みを再開するときの候補（同 spec §10・最善手 −1.3〜−1.8 手/局・実装の手引きあり）。**13路＋と19路＋だけ `TRAPS_WHEN_BEHIND = True`**＝負けている手番は `min_winrate` とヨセの確保を
外して罠を続ける（最善手だけで粘る動きはユーザーの決定で廃止）。基底の難解は従来どおり最善手で粘る。9路＋は下の終局レポート引き下げの 3 キーのどれかが ON のときだけ罠を続ける（`_traps_when_behind`）。
**罠だけでは劣勢は作れない**（相手が間違えてリードが戻る）ので「自然な損の手」が主で、E は順位に半分だけ足す。

### 序盤を速く打つ（opening_fast_moves）

19路＋だけに**序盤を速く打つ**（`enigma19plus_opening_fast_moves`・既定 OFF・spec `2026-12-20-enigma-opening-fast-design.md`）がある＝9段に任せる手番の最初の N 手だけ探索を減らす（1 手 1.3〜1.7 → 0.2〜0.3 秒）。着手前の解析を減らすときの落とし穴: フル解析を同時に出すと途中の結果で候補の並びが変わり「序盤の劣勢」・委譲・差し替えが別々の最善手を見るので、補充は着手の後に出す。

### 終局レポート引き下げ（target_accuracy / surplus_trap_max_loss / forced_hp_guard）

13路＋と19路＋だけに**終局レポート引き下げ**（`enigma{13,19}plus_target_accuracy` / `_surplus_trap_max_loss` / `_forced_hp_guard`・`EnigmaDeficitMixin.REPORT_DEFAULTS`・既定 `0 / 0.0 / 0.7` = OFF）がある＝自然さ（`own_hp`）と受けにくさ（`E` / `find_hp`）を保ちつつ `ai_top_move` と `accuracy` を下げる 4 本柱＋`enigma_live_report` 制御。確保ライン `SURPLUS_RESERVE` は 13路 `6.0` / 19路 `10.0`、終局帯スワップは `visits >= 10`（`ENIGMA_REPORT_TERMINAL_MIN_VISITS`）を要求。**3 キーは独立したスイッチではない**＝どれか 1 つで約 8 つの変更の束（9段候補の注入・最善手への `own_rare` 加点の停止・差し替えの出口など）がまとめて ON。**第2世代 Task 1（2026-12-21）**: 束が ON のとき、差し替えの出口と勝勢の差し替えは最善手の罠を壊さない（E >= 0.7 × 最善手。13路は 2026-12-21 に E >= 0.5 × min(最善手, 2.5) へ緩め、受けやすい手〈find > 0.5〉の禁止は保ち、勝勢の差し替えでは E >= 0.3・find <= 0.25 の手も残す＝クラス属性 `TRAP_KEEP`。劣勢演出 50 手で束の下げ幅 −0.8 → −4.4pt。E は全体で保つが、50 手からは下がる）。余剰リードの罠は 1 手の上限を広げ（余剰の 65%／ヨセ 55%・超大差は設定の 1.5 倍まで・正確度が目標に届いた後も絞らない）、cap の外の帯も追加で読む。**第2世代 Task 2（2026-12-21・§8）**: 束が ON のとき、通常の外しの加点を「9段が打たない手ほど」（own_rare）から「9段が自然に打つ手ほど・受けやすい手は除く」（擬装自然度 0.45）へ替え、E < 1 の小技の reply_rare を減らし、罠の輪を受けやすい手（find >= 0.5）に付けない。第2世代 Task 3（2026-12-21・束 ON のときだけ）: 劣勢演出の罠の窓が開いている手番は序盤の劣勢を罠の後へ回し、序盤の劣勢は受けやすい損な手と最善手の中くらいの罠を潰す手を打たず、損を find で割り引き E を足した順位で選ぶ（オフラインでは find >= 0.7 の手と罠を壊す手が 0、打つ手番は 19路 −18%・13路 −26%）。第2世代 Task 4（2026-12-21）: 序盤の劣勢・最善手の差し替え・序盤の自然な手でも先読みを出し（序盤を速く打つ窓を除く）、束 ON の先読み wave2 は次の手番の親 humanSL と注入 9段候補も温める（判定は変えない）。第3世代（2026-12-21・spec `2026-12-21-enigma-plus-v3-competitive-lowering-design.md`・ユーザー条件「勝率は 6〜7 割に下がってもよい」「気にならない範囲の人間らしさの緩和はよい」）: Task A で余剰リードの罠を広げ（正確度が目標に届かない間は確保ラインを 13路 1.5・19路 2.5 目に下げ、大罠が無くても受けにくい自然な手へ外す）、半強制帯（最善手の 9段 hp 70%〜guard）の条件を緩め、Task B で序盤の劣勢と劣勢演出の罠をヨセの手前まで延ばした（延長区間は 2 目の劣勢で止め、1 手 3 目まで）。

### 9路＋の終局レポート引き下げ

**9路＋の終局レポート引き下げ**（2026-12-22・同じ 3 キーと「序盤の劣勢」3 キー・既定 OFF＝ビット同一・spec `2026-12-22-enigma9-v3-design.md`）は、9路だけの動きを 4 つ持つ: (1) 余剰から払わない外しは「損 − E <= 0.3」、負けている手番の外しは損 1 目まで。(2) 選んだ手だけ 1000v で読み直し、リードが 0.7 目以上下がったら選び直す（`_confirmed_generate_move`。500v の検証は 1 局に約 0.55 手、損を 2 目以上小さく見積もる）。(3) 最善手になる手番の最後の差し替え（`enigma_report_last_resort_pick`・費用 = 損 −（E − 最善手の E）<= 1.5・正しく応じられてもリードが残る手だけ）。(4) ヨセ判定を「所有率 0.9 未満の点が `unsettled_max` 以下」で毎手番やり直す（`_yose_rule`。従来の判定は 34 手目以降の 87% をヨセにしていて罠が止まっていた）。最初の 6 手は従来の net（9段が打たない手ほど加点）のまま＝研究外し。**一致率と正確度は同じリードを取り合う**: 小さな外しを増やすと 3.5 目以上の損（1 手で正確度 −7.7）を払えなくなり、正確度が戻る。計測相手は `--ranks proyear_2023 --opp-max-loss 3 --opp-filter-prob 0.5`（囲碁クエスト 2500 相当・人の棋譜で合わせた）。rank_9d は E と find の予想に使うモデルなので相手にしない。

### 9路＋の先読みの始め方

**9路＋の先読みの始め方**（2026-12-23・spec `2026-12-23-enigma9-speed-design.md`・選ぶ手は変えない）は他の路数と違う: (1) `_generate_move` の間は `_start_ponder` を預かり（`_hold_ponder`）、読み直しが済んで打つ手が決まってから 1 回だけ始める。選んだ時点で始めると、読み直しが先読みの 2500 visits と GPU を取り合って約 3 倍遅い。(2) 子局面を読まずに決めた手番は `own_first=True`＝自ノードのフル解析が済んでから応手 5 手とその子局面を温める（その手の子局面の humanSL があるかで分ける。選択の側は読んでいない手でも `_start_ponder(gtp, None, …)` を呼ぶので、呼ばれたかどうかで分けると先読みが黙って始まらない）。(3) 応手 3〜5 番手の子局面も、自ノードのフル解析が済んだ後に 1 本ずつ温める（`PONDER_EXTRA_WAVE2`）。
- **黒番の初手は対局の前に温める**（`first_move_warmup.py`・同 spec §12）— 開始待ちの間と、小窓で監視を押す前に、空の盤で `generate_move` を1回走らせて結果を捨てる。初手は 9路 1.7 → 0.6 秒・13路 1.2 → 0.4 秒・19路は切り替え直後の1局目だけ 0.5 → 0.3 秒。対象の戦略は `WARM_STRATEGIES`
- **自ノードのフル解析より先に先読みを足さない** — その深さは終局レポートと `enigma_live_report` → `need_acc_drop` に効く。済む前に相手が打つと 200 visits のまま残る
- **先読みで足したクエリのノードは必ず `game._enigma_ponder` に載せる** — 載せないと相手の着手で打ち切られず、次の手番の解析が遅れる
