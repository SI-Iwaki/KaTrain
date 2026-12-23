---
description: 上流との同期状態・エンジン切替の経緯・Smart App Control による katago のブロック（WinError 4551）の仕組みと切り分け
paths:
  - "katrain/core/engine.py"
  - "katrain/KataGo/**"
  - "tools/warm_katago_sac.ps1"
---

# 環境（上流同期・エンジン切替・Smart App Control）

上流の修正を移植するとき、エンジン／モデルを差し替えるとき、起動や `cargo` が 4551 で失敗したときに読む。

## 上流との同期とエンジン切替

- 上流との同期: git remote `upstream`（`git fetch upstream --tags` で最新を取る。fork は v1.17.1.1 の tarball 起点で git 履歴を共有しないので merge はできず、cherry-pick も効かない＝差分を読んで手で移植する）。**2026-09-04 に v1.20.0 までの修正を移植済み**: エンジンのスレッド競合修正（`query_generation`・RLock・stdin flush をロック外へ）、`Game` のロック整理と `expected_node`、AI 待ちループの `raise_if_discarded`（新規対局中に AI が考えていると固まるバグ）、未知の戦略名のフォールバック、GIB パーサ、`show_move_numbers` / `anim_pv_moves` 設定、KataGo ダウンロード一覧 v1.18.1。**移植しなかったもの**: KivyMD 撤去（`widgets/material/`）、`pysgf` への置換、リモートエンジン（websocket）、ruff 整形、Ctrl+H への reset-analysis 移動、同梱エンジン／モデルの更新（TensorRT 版は手動管理＝解析条件が変わるので校正のやり直しが要る。**2026-09-04 に A/B 実測のうえ v1.18.2 CUDA＋transformer b10c384 へ切替**: 難解の E 尺度は不変、解析は +34〜54% 速いが、詰碁 E2E の回帰点 2 件〈F2@4・AA@6〉がネット起因で 3/3 壊れた。**同日に詰碁を再校正済み**（同ディレクトリの results §8）: AA@6 は PV コウ検出の「打つ側の既存コウ」除外〈判定のみ・解析不変〉で 3/3 回復、F2@4 はネットの読みそのもの＝既知限界、O@0 は PV 依存の揺れ 1〜2/3。回答帳 538 手順は 320→302〈破損 60・回復 42＝機構別の失敗率は不変の拡散した揺れ〉、閾値〈gain_epsilon / points_epsilon〉は反実仮想で差引 +4 以下＝動かさない。記録と切替用 config は `docs/superpowers/specs/calibration-data/engine-ab/`）

## KataGo の NN バッファの大きさ（2026-12-23・spec `2026-12-23-enigma9-speed-design.md`）

KataGo は盤の大きさに関係なく `maxBoardXSizeForNNBuffer` / `Y`（既定 19）の広さぶん計算する。9路の盤はバッファ 9 で同じ visits が 2.6〜3.3 倍、13路はバッファ 13 で着手までの時間が約半分になる。AI がすべて 9路専用（または 13路専用）の戦略のときだけ、`KataGoEngine.prefer_board_len` が裏でその路数用のプロセスを起動し、クエリが無い瞬間に差し替える（判定は `board_watch.engine_board_len`・呼び出しは `__main__._sync_engine_board_len`。小窓で戦略を選んだだけでも準備を始める）。

- **起動引数は `-override-config` の値に足す** — `analysis_config.cfg` に書くと 19路の盤が開けなくなる
- **`engine.katago_process` を長く握らない** — 対局の途中で別のプロセスに差し替わる。使う直前に取り直す（書き込みスレッドはロックの中で取り直している）
- **差し替えると NN キャッシュは空になる** — 着手時間を測るときは切り替えが済んでから始める（`flow9.py`）
- **盤の大きさを足すとき**は `ENGINE_SMALL_BOARD_LENS` に足す前に `calibration-data/enigma13-speed/value13.py` の形でその路数の値の一致を測る（測ったのは 9路と 13路）
- **`KataGoEngine` を直接作る道具（自己対局・batch_eval）は切り替えない** — 19路用のまま動くので、過去の計測と条件は変わらない

## WinError 4551（Smart App Control）

**起動が `[WinError 4551] アプリケーション制御ポリシーによってこのファイルがブロックされました` で失敗したら**: Smart App Control（SAC）が未署名の katago を止めている。**2026-11-13 にユーザーが SAC をオフにした**（`HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy` の `VerifiedAndReputablePolicyState` = 0。累積更新 KB5083769〈2026-04〉以降は再インストールなしでオン／オフできる＝Windows セキュリティ → アプリとブラウザーの制御 → スマート アプリ コントロール）ので、4551 が出たらまずこの値が 1 に戻っていないかを見る。SAC オンのときの仕組み（実測 2026-11-13）: 許可判定は NTFS 拡張属性 `$KERNEL.PURGE.ESBCACHE` に載り、オフセット 0x20 の FILETIME が**許可の有効期限**（前回の許可から約24時間・DLL によっては数日。期限切れのファイルは全部止まり期限内は全部通る、で全ファイル一致）。**再起動しなくても期限切れの次の起動でクラウドに再照会され、拒否されうる**（11/12 20:09 に通った cuda 版が 22:02 に期限切れ → 00:44 の KaTrain 起動で拒否。新しいコピーを作って照会し直させてもその場で拒否、13分待っても回復しなかった）。拒否の直後の再試行はクラウドに聞き直さない（イベント 3118 の `DefenderMadeCloudCall=false`）。期限内に起動しても期限は延びないので、ログオン時に空打ちする `tools/warm_katago_sac.ps1`（タスク `KaTrain-WarmKataGoSAC`・ログ `~/.katrain/logs/sac_warmup.log`。SAC オフの間は無害な no-op）では日中の期限切れを防げない。旧記述の「再起動後の初回だけ止まり数分で自然回復」は一部の現象でしかない（2026-09-09 の実測はそうだった）。同スクリプトは 2026-11-13 まで、exe が拒否されると直前の exe の終了コードを読んで **OK と誤記録**していた（修正済み）。**自己署名では効かない**（信頼された CA の証明書による署名なら通る）。切り分けは `Get-WinEvent -LogName Microsoft-Windows-CodeIntegrity/Operational` の 3077/3033（ブロック・ファイル名入り）と 3118（`DefenderMadeCloudCall` / `DefenderCloudHTTPCode`）、`fsutil file queryEA <exe>`。詰碁資料などに出てくる `cargo` の `os error 4551` も同じ SAC が原因

## 技術スタック

- **言語**: Python 3.12
- **GUI**: Kivy
- **AIエンジン**: KataGo v1.18.2（CUDA 13.2＋cuDNN 9.24 版・`~/.katrain/katago-v1.18.2-cuda/`）＋ transformer ネット `b10c384h6nbttflrs`（2026-09-04 に v1.16.4 TensorRT＋b18 から切替。A/B の記録は `docs/superpowers/specs/calibration-data/engine-ab/`。**詰碁は同日に再校正済み（engine-ab results §8）: AA@6 はコウ検出器の修正で回復、残る既知失敗は F2@4〈ネットの読み〉と O@0 の揺れ〈1〜2/3〉、改修後の E2E ベースライン 25〜27/29**。旧構成は `~/.katrain/katago.exe`＋`katrain/models/kata1-b18…` と `config.json.bak-20260904-pre-cuda` に残してある）
- **GPU**: NVIDIA GeForce RTX 3080
- **ビルド**: hatchling / uv（依存パッケージの導入は `uv sync`）

**ランタイム設定ファイル**（`C:\Users\iwaki\.katrain\`）:
- `config.json` — KaTrain全体の設定（エンジンパス、モデルパス、AI設定等）
- `analysis_config.cfg` — **エンジンには参照されていない**（実測 2026-08-03）。`engine.py` の `cfg = find_package_resource(config["config"])` は `config.json` の `engine.config`（値=`"katrain/KataGo/analysis_config.cfg"`）をパッケージ相対パスとして解決するため、実際にエンジンへ渡されるのは**パッケージ同梱** `katrain/KataGo/analysis_config.cfg`（git管理・実効 `numAnalysisThreads=12`）。`-override-config` で上書きされるのは `homeDataDir` キーのみ。このファイルを編集しても効果がない
- `katago.exe` — 旧 KataGo v1.16.4 TensorRT 版（2026-09-04 まで本番）。本番は `katago-v1.18.2-cuda/katago.exe`（CUDA 版・DLL は pip の NVIDIA ホイール由来）。`katago-v1.18.1-trt/`（TRT 10.9）・`katago-v1.18.1-trt1016/`（TRT 10.16.1）は A/B 用に残置。`config_ab_*.json` は腕の設定
- `b18c384nbt-humanv0.bin.gz` — humanSLモデル（`config.json`の`humanlike_model`が空だとhumanSLProfile系の全戦略が動作しない）

## やってはいけないこと（エンジン設定）

- **`analysis_config.cfg`や`katago.exe`を直接編集しない** — ランタイムエンジン設定は手動管理
- **エンジン設定を変えるときに `C:\Users\iwaki\.katrain\analysis_config.cfg` を編集しない** — エンジンが読むのは config.json の engine.config が解決するパッケージ側 `katrain/KataGo/analysis_config.cfg`（実測 2026-08-03: ~/.katrain 側の numAnalysisThreads 4→8 編集は no-op だった）。編集前に実効ファイルを engine.config → find_package_resource の解決で確認する
