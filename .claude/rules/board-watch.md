---
description: 盤面監視モード（board_watch / screen_marker / screen_cursor / move_difficulty）の機能の全体像と設定キー
paths:
  - "katrain/core/board_watch.py"
  - "katrain/core/screen_marker.py"
  - "katrain/core/screen_cursor.py"
  - "katrain/core/move_difficulty.py"
  - "katrain/core/move_candidates.py"
  - "katrain/core/board_spectate.py"
  - "katrain/core/screen_ocr.py"
  - "katrain/core/screen_ocr.ps1"
  - "tests/test_board_watch*.py"
  - "tests/test_screen_*.py"
  - "tests/test_move_difficulty.py"
  - "tests/test_move_candidates.py"
  - "tests/test_ring_difficulty_prefetch.py"
  - "tests/test_board_spectate.py"
  - "tests/test_screen_ocr.py"
  - "tests/test_spectate_*.py"
  - "katrain/core/compact_window.py"
  - "katrain/gui/compact_view.py"
  - "katrain/gui/widgets/compact_panel.py"
  - "tests/test_compact_*.py"
  - "katrain/core/board_overlay.py"
  - "katrain/gui/overlay_view.py"
  - "tests/test_board_overlay.py"
  - "tests/test_overlay_view.py"
---

# 盤面監視

盤面監視まわりを触る前に読む。一次記録は `docs/superpowers/specs/2026-08-18-board-watch-design.md`（追記6〜14）。

`board_watch.py`: BlueStacks 上の対局アプリの着手を検出して人間側の手として片方向注入（トグル `ctrl+alt+d`）。**KaTrain の AI の色は対局画面の手前（下）の対局者アイコンから自動判定**して設定中の戦略をその色へ移し、監視中にアプリで次の対局が始まれば〈2子以内の序盤形＋逆色のアイコン＋3周〉自動で新規対局に張り直す＝連続対局〈黄盤・野狐 PC 版・野狐スマホ版。木目盤アプリは設定どおり＝spec 追記10・13・17〉。AI の着手はアプリ盤の該当交点の真上に輪を出して示す（`screen_marker.py`・設定画面 general 節のドロップダウン〈表示しない／6色〉＝`board_watch.highlight_color`。同じ行の「難易度」チェック〈`board_watch.highlight_difficulty`〉で輪を局面の難しさで塗り分ける＝明らか緑／難解赤／普通は設定色〈13路・19路は別の判定＝速着手緑／長考手赤・spec 追記21〉・相手の着手と同時に humanSL 9段 8visits を先回り＝輪は待たない・判定は `katrain/core/move_difficulty.py`・spec 追記11。監視の自前キャプチャからは `WDA_EXCLUDEFROMCAPTURE` で除外＝spec 追記6。対応盤は黄盤〈囲碁クエスト系〉＋明るい木目盤アプリ〈detect_board 失敗時に格子線検出へ自動フォールバック・9/13/19路〉＝spec 追記7、＋野狐囲碁の PC 版〈淡い黄の盤＝黄盤検出も通るので盤の色で判別して必ず格子線検出で読む・空点の四角カーソルは石にしない・窓は `board_watch.window_title` の「対局室」〈config.json には JSON のエスケープで書く＝Kivy の JsonStore は cp932 で読むので生の日本語は化ける〉・自分の色はユーザー一覧の自分の行の赤いピンの左隣の石アイコンから読む〈`fox_self_color`・黄盤と同じく AI の色の入れ替えと連続対局が動く・自分が黒の実物は未確認＝spec 追記13〉・途中から ON にしたときの手番は直前手の印から読む〈`last_mover_color`・囲碁クエストの赤い四角・木目盤アプリの輪も同じ＝対応する盤すべて＝spec 追記14〉・観戦は対象外＝spec 追記12。観戦は別モード＝下の「観戦モード」節〉。さらにその交点へ**マウスカーソルも運ぶ**〈`screen_cursor.py`・同じ行のチェック`board_watch.move_cursor`・既定 OFF。`SetCursorPos` だけでクリックはしない／新しい手のとき1回だけ＝毎周運ぶとカーソルが貼り付く／アプリが前面のときだけ＝前面化はしない＝spec 追記8〉。対局が5分進まなければ監視は自動停止〈`board_watch.auto_stop_sec`・相手待ちが20秒を超えたら 50ms→400ms に減速＝アプリの投了・時間切れは KaTrain に伝わらないので終局後の空回り対策・spec 追記9〉）／ `tsumego_autoloop.py`: 詰碁の自動ループ（ADB でアプリを操作。トグル `ctrl+alt+d` ではなく `ctrl+alt+a`。spec `2026-08-23-tsumego-autoloop-design.md`）

## 開始待ち（spec 追記19・2026-12-24）

開始時に盤が読めなければ、盤が出るまで待って自動で始める（`BoardStartWaiter`・`_board_watcher` に kind="waiting" で置く）。回帰は `tests/test_board_watch_start_wait.py`。

- **`_board_watcher` があることを「対局を監視中」とみなさない** — 開始待ちの間も入っている。盤の位置や対局に関わる処理は `_board_watch_kind` を見る
- **待っている間に `AppBoardReader` を使い回さない** — 画面の切り替わり途中で決めた盤の位置が残り、ずれたまま空盤として安定して読める
- **待つ前に `compact_prepare_watch()` を呼ばない** — 開いている棋譜の続きを AI が打ち始める
- **待つ間に KataGo を次の対局に合わせる** — 開いている碁の盤の大きさは見ず、戦略の路数の NN バッファに切り替える（`BoardStartWaiter.old_game`）。難解＋（9/13/19路）はさらに空の盤の黒番の初手を読んでおく（`first_move_warmup.py`・結果は捨てる・spec `2026-12-23-enigma9-speed-design.md` §12〜§14）

## 野狐囲碁のスマホ版（spec 追記17・2026-12-17）

BlueStacks の縦画面の野狐囲碁。盤は木目盤経路（格子線検出）でそのまま読める。自分の色は盤の上の帯の**左のアバターの左上の角の石**（左＝自分・右＝相手。左右は色で決まらない）から `board_watch.fox_mobile_icon_colors` で読み、`AppBoardReader.player_icon_colors` が格子線で読む盤で PC 版のピン → スマホ版の順に試す。以降（開始時の色の入れ替え・連続対局）は黄盤と同じ経路。回帰は `tests/test_board_watch_foxm.py`。

やってはいけないこと:

- **色の読み方を `_pale`（淡い黄の盤）で分けない** — 同じアプリの盤がフレームによって黄盤検出を通ったり（`_pale`）通らなかったり（木目盤）する（実スクショ 2 枚で 1 枚ずつ）
- **アイコンの位置を格子線から取らない** — 格子線の位置は盤サイズで変わる。盤の外形の幅に対する比で持つ
- **探す範囲を広げない・最も埋まった中心だけを見ない・外側の弧を全周にしない** — どれもアバター（利用者が選ぶ任意の画像）を石と読むか、石を読めなくする（spec 追記17 の箇条）
- **実機で未確認の点を確認済みと書かない** — 次の対局の開始直後の帯・9/13 路・ほかの利用者のアバター・観戦時の帯は未確認。違う画面が来たら `python -m katrain.core.board_watch --save-sample` で撮る

## 観戦モード（spec `2026-11-15-spectate-watch-design.md`）

プロ同士の対局など、黒白とも画面から来る対局を KaTrain に取り込んで勝率・目差と各手の分析を見るモード。AI は打たず、輪・カーソル・先読み・自動停止・停滞警告は出さない。トグルは `ctrl+alt+w`（設定 `board_watch.spectate_hotkey`）、ポーリング周期は `spectate_poll_ms`（既定 1000）。

- 操作バー: 自動反映 / 今すぐ反映 / 対局情報（ルール・コミ・アゲハマ・次の手番）/ 終了。自動 OFF の間に溜まった手は「今すぐ反映」でまとめて追記し、順序が推定になる手にはコメント「順序は推定（まとめて反映した N 手）」を付ける（自動 ON で確認窓内に2手が来たときも同じ）
- ファイル: `board_spectate.py`（同期判定 `spectate_sync`・`SpectateWatcher`・対局情報の読み取り `read_spectate_info`）、`screen_ocr.py` / `screen_ocr.ps1`（Windows 標準 OCR で野狐のパネルを読む）、`__main__.py` のセッション処理 `_do_spectate_*`、盤種の表 `BOARD_PROFILES`（`board_watch.py`・`reads_info` が True の盤種だけ対局情報を自動で読む）
- 新しい盤種の調査用に `python -m katrain.core.board_watch --save-sample [窓タイトル]` で窓を `~/.katrain/board_samples/` へ PNG 保存できる
- アプリが過去の局面・変化図を出している間は反映を待つ（`spectate_sync` の `behind`: 増えた石が無い／野狐の `[N手目]` が本譜の末尾より前か同じ）。野狐以外の盤は手数が読めないので変化図と本物の着手を区別できない

やってはいけないこと:

- **`reconcile` を観戦のために緩めない** — 観戦は別の純関数 `spectate_sync` で判定する（対局監視の安全側の判定を壊さない）
- **アゲハマのコミ換算を面積ルールに掛けない** — エンジンに渡すコミ `komi + agehama_w - agehama_b` は地を数えるルールのときだけ。2026-11-15 に KataGo で検証（9路・日本ルール・3000 visits）: 全手順を再生 -3.13 / initialStones でオフセット無し -4.10 / オフセット有り -3.21。中国ルールは -3.54 vs -3.58 でアゲハマは結果に影響しない
- **OCR の癖を忘れない** — Windows OCR は本番の切り出しで「0」を「ロ」と読み、「黒コミ」のラベルも誤読する。ラベルでなくコミの表記そのもので解釈し、ロ／〇／O は 0 として扱う。パネルの切り出しを窓の右端まで広げない（サイドバーが入るとコミの行が消える）
- **「取り込み後に数えた取り石」を `game.prisoner_count` から取らない** — それは表示中のノードの値で `capture_base` を含む。root から末尾まで再生して数える（`counted_captures`）
- **新規対局ポップアップの前に対局者を戻す** — ポップアップは `_do_new_game` のあとに対局者ウィジェットを読み直すので、観戦前の対局者は `spectate_end_for_new_game` で先に戻しておく

- **実機確認（2026-11-15・野狐の観戦）で直した点**: (1) 帯のボタンは高さとフォントを固定する（`SizedButton` は高さ未指定だと文字が巨大化して上のパネルへはみ出す）。帯は 2 段（文言／ボタン）で、先頭の「盤を拡大」が右パネルを畳む（`spectate_panel_hidden`・畳んでいる間は勝率と目差 `spectate_eval` を帯に出す）。(2) 日本ルールの部屋のコミ表記は「黒6.5目コミ出し」＝`parse_fox_panel` が「N目…出し」を数字で拾う。(3) 黒白 1 手ずつの 2 手は順序が決まるので`estimated` にしない（10 秒の早碁では確定待ちの間に 2 手進むのが普通）。(4) 対局情報の数字欄は`numeric_input_filter` で全角を半角に直す（日本語入力のままだと欄のフォントに無く豆腐になる）。画面の確認は別プロファイルで起動して `Window.screenshot` を撮る（窓の幅は 4 の倍数にする＝そうでないと画像が斜めに歪む）

## 複数候補の表示と差し替え（spec 追記15・2026-11-19）

設定画面の輪の行の「候補」チェック（`board_watch.highlight_candidates`・既定 OFF）で、決定手の太い輪に加えて細い輪＋輪の内側の字を出す。字は 最＝KataGo の最善手／感＝第一感（humanSL 9段の確率最大・悪手でもそのまま）／人＝悪手でない中で 9段の確率最大（第一感の損失が 2 目を超える・KataGo が読んでいない、のときだけ別の点に出る）／全＝最善手と第一感が同じ点／罠＝決定手が罠。同じ点の役割は 1 つの輪にまとめる（1 点に最大 2 字・輪は最大 4 つ）。表示した候補をアプリで打つと KaTrain の決定手をその手に差し替える（`board_watch.candidate_swap`・既定 ON）。候補以外の点は従来どおり警告。

- ファイル: 判定 `katrain/core/move_candidates.py`（`candidate_roles` / `candidate_marks` / `ring_roles_of` / `swap_targets`）、描画 `screen_marker.py`（`mark_bgra`・`MarkerSet`）、差し替えの判定 `board_watch.swap_candidate`（verdict `swap`）と `BoardWatcher._on_swap_verdict` / `_resolve_swap`、本体 `__main__._board_watch_marks` / `_do_board_watch_swap`、盤の置き換え `Game.replace_last_move`
- 重ね描きの「候補」が出ていて `highlight_letters`（false・設定画面の「字」）が OFF なら、字の代わりに輪の形と損失の数字で示す（`move_candidates.mark_shape`・`board_overlay.ring_shapes_enabled`・spec 追記20）。最善手は重ね描きの塗りで分かるので輪を出さない
- 設定キー: `highlight_candidates`（false）／`candidate_swap`（true）／`candidates_max_loss`（2.0＝「悪手でない」の上限・目。GUI なし）
- 罠の記録は戦略の `ring_decision` → 着手ノードの `ai_decision`（`generate_ai_move`）。難解 / 難解＋と擬態が書く

やってはいけないこと:

- **罠かどうかを着手ノードに記憶しない** — ノードが現局面になるのは `game.play` の中、戦略の記録が付くのはその後。すき間で監視スレッドが計算すると「罠でない」が固定される。役割（最・感・人）だけ記憶し、罠は毎回読む
- **難解の記録を `last_decision_info` に書かない** — 自己対局ハーネスと batch_eval は `last_decision_info` を持つ戦略を「判定情報あり」として集計する。輪の表示用は `ring_decision`
- **第一感が悪手かどうかの判定に visits の下限を掛けない** — 通常解析は visits を数手に集中させるので、掛けると第一感が浅いだけの手番で「人」が別の点へ飛ぶ。下限を掛けるのは代わりの手を選ぶときだけ
- **字を輪の色で塗らない** — 2 字は輪の線に掛かるので同じ色に沈む（赤い輪の上の「罠感」が読めなかった）。白＋黒い縁取り
- **バッジを輪の外に出さない** — 囲碁は候補が隣の交点に並ぶ。将棋の marker.py の四隅バッジは隣どうしで重なる（モックで確認）
- **差し替えの反映待ちを手数で見ない** — 差し替えは手数が変わらない。最終手が差し替え先になったかで見る（`_resolve_swap`）
- **`swap_candidate` から「相手の 1 手つき」の分岐を外さない** — 早碁では確定前に相手の石が載り、外すと mismatch から戻れない
- **差し替えで最終手のノードを分岐として残さない** — `children[0]` を辿る集計・保存が打たれなかった手へ進む。親から外す
- **設定画面の輪の行にコントロールを足したら実際に起動して撮る** — `python tools/manual_screenshots.py --out <dir> --groups settings`。4 つ目と 5 つ目でラベルが 2 行に折れた

## 混んだ盤の格子線検出（spec 追記16・2026-11-20）

格子線で読む盤（野狐・木目盤）は、石が増えると `detect_wood_grid` の第1段（ピーク列フィット）が不成立になる（19 路で 190 手前後から）。そのときだけ第2段が走る: 櫛フィット `_wood_comb_axis` → 縦横を一緒に決める `_wood_fit_crowded` → 2次元の検算 `_wood_crosses_confirmed`（すべて `tsumego_capture.py`）。第1段が通る盤は従来とビット同一。回帰は `tests/test_board_watch_crowded.py`。

やってはいけないこと:

- **`WOOD_LINE_MIN_FRACTION` や `WOOD_FIT_MIN_COVERAGE` を下げて混んだ盤に対応しようとしない** — 白石の陰影が作る偽の細線（16〜49）と、ほぼ隠れた本物の線（38〜48）が重なっていて閾値では分離できない
- **櫛フィットから2次元の検算を外さない** — 1次元のプロファイルだけだと、ずれた櫛が石の縁の細い影を拾って通る（合成盤で 1 セルずれた格子・別の盤サイズ・ランダムな線の受理を実測）。正しい格子は「腕が全部見える交点の数＝空点の数・一部だけ 0」になる
- **格子線検出を変えたら「読めた数」だけでなく「誤った格子を受理した数」を数える** — 読めないのは警告で済むが、誤った格子は石の並びごと別物になる
- **監視が途中から「盤面を認識できません」になったら、まず盤の混み具合を疑う** — 監視中はキャッシュした格子線で読むので、混んだ盤でも1回読み損ねるまでは動き続ける＝失敗が表に出るのは読み損ねた瞬間で、原因（再検出が通らない）はその前から成立している。再現用のフレームは `python -m katrain.core.board_watch --save-sample` で取る（アプリを閉じる前に）

## 戦略の路数の警告（spec 追記18・2026-12-17）

路数専用の戦略（`BOARD_LEN` を持つ 難解・難解＋・擬態・一致率ひかえめ／一致率追随）を違う路数の盤で監視すると、
開始時にログへ1行出し、路数が合わない間はバナーの「監視中」を橙の警告に差し替える（`strategy_board_len` /
`strategy_size_warning` / `watch_status_with_size_warning`・配線は `__main__._board_watch_game_status`）。開始は止めない。
回帰は `tests/test_board_watch_size_warning.py`。

やってはいけないこと:

- **警告を開始時の `_board_watch_status` 1回で済ませない** — 「監視中」は局面が変わるたびに出し直されるので最初の周で消える
- **路数専用の戦略を足したら `BOARD_LEN` をクラスに持たせる** — ゲートに路数を直書きするなら `_STRATEGY_FIXED_BOARD_LEN`
  にも足す。どちらも無いと警告が出ない（`BOARD_LEN` を持つ戦略はテストが一覧から拾う）

## 小窓（spec `2026-12-22-compact-window-design.md`）

対局アプリと並べるために、KaTrain の窓を小さい表示に切り替える。窓は1つのままで、全体表示 ⇔「グラフ＋レポート」⇔「盤」。設定キーは `board_watch.view_hotkey`（既定 `ctrl+alt+s`）、状態は `ui_state/compact`（page / report / board / strategy）。起動は `python -m katrain --compact`。

- **画面を読む処理を足すときは、busy を立ててから `self.compact_guard_capture()` を呼び、その後で読む**。小窓は最前面なので、除外しないと盤に写り込む。順序が逆だと 0.5 秒ごとの `_compact_tick` が除外を外しうる
- 小窓の大きさを `ui_state` の size/left/top に書かない（終了時は `compact_close_geometry()` の値を使う）
- `update_gui` は「グラフ＋レポート」の間、盤を描き直さない。盤へ戻るとき `compact_enter` が描き直す
- 表の部品は1度だけ作って値を書き換える（作り直すと Kivy の bind が遅くなる）
- 両者人間のときに小窓で選んだ戦略は覚えるだけで、`_do_board_watch_start` の先頭の `compact_prepare_watch()` が AI に入れる（選んだ時点で入れると、読み込んだ棋譜の続きを AI が打ち始める）
- **小窓のボタンの上に、行数の変わる文を置かない**。警告が伸びるとボタンが動き、押しても外れる（実測 2026-12-23: 終局直後の停止が効かなかった）
- 小窓の間だけ `SDL_MOUSE_FOCUS_CLICKTHROUGH=1`。外すと、対局アプリを触った直後の1回目のクリックが捨てられる。**クリックの試験は本物のマウスで、先に対局アプリをクリックしてから行う**（`Window.dispatch` では再現しない）
- ルールとコミの行（spec §7）: 選んだ値は `game/rules`・`game/komi`。盤が同じだと監視の開始は局面を取り込まないので `compact_align_rules()` で開いている碁に合わせる。監視中の変更は `_compact_set_game_rules`: 今の局面だけ通常の読み（`analyze_fast` にすると AI が浅い読みで打つ）
- kv に訳文を出す関数は `i18n._` を引数で渡す（関数の中で引くと、言語が決まる前の英語のまま残る）
- 小窓の間は対局を動かすキーを無視する（`compact_on_key`）。ポップアップは全体表示に戻してから開く

## 重ね描き（spec `2026-12-22-board-overlay-design.md`）

アプリの盤の真上に、地の見込み・死にそうな石・候補手の損失を直接描く。設定は `board_watch.overlay`（`on` / `off`・同梱の既定 `off`）と `board_watch.overlay_layers`（`territory` / `dead` / `moves`・既定は後の2つ）、表示と非表示の切り替えは `board_watch.overlay_hotkey`（既定 `ctrl+alt+e`。`ctrl+alt+z/x/c/v` はユーザー設定で詰碁キャプチャが使っている＝2026-12-23 に `v` で衝突した）、種類ごとの ON/OFF は小窓の「地」「死活」「候補」ボタン（spec §6）。対局監視と観戦で動く（詰碁では出さない）。

- ファイル: `board_overlay.py`（印の決定・描画・窓・監視との照合 `OverlayFeed`。Kivy 非依存）、`gui/overlay_view.py`（KaTrain とのつなぎ）。回帰は `tests/test_board_overlay.py` / `tests/test_overlay_view.py`
- **アプリに今出ている盤と一致する局面だけを描く**。監視の `get_state_fn` を包み、監視が判定に使った盤（`current_grid` / `previous_grid`）と観測した盤を比べる。`game.stones` を読み直すと監視とずれる
- 印の座標は (行, 列)・上が 0。KaTrain の `coords`（(列, 下からの行)）と取り違えると対角線で反転する。テストは対角線から外れた点で書く
- 重ね描きは**輪と小窓のすぐ下**に置く。最前面の窓のいちばん下にすると、対局アプリが「常に手前」のとき隠れる（実測 2026-12-22）
- 監視の画面キャプチャから除外してあるので、画面を撮っても写らない。目で確かめるときは監視を止めてから除外を外して撮る
- 監視の周回を止める処理を足したら `overlay_close()` も呼ぶ。周回が止まると盤の変化に追従できず、古い印が残る（観戦の自動反映 OFF で実際に踏んだ）
- 重ね描きの例外を監視へ伝えない（`OverlayFeed.sync` が受け止めて記録する）
