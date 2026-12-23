import copy
import json
import os
import queue
import subprocess
import threading
import time
import traceback
from typing import Callable, Dict, List, Optional

from kivy.utils import platform as kivy_platform

from katrain.core.constants import (
    OUTPUT_DEBUG,
    OUTPUT_ERROR,
    OUTPUT_EXTRA_DEBUG,
    OUTPUT_KATAGO_STDERR,
    DATA_FOLDER,
    KATAGO_EXCEPTION,
    PONDERING_REPORT_DT,
)
from katrain.core.game_node import GameNode
from katrain.core.lang import i18n
from katrain.core.sgf_parser import Move
from katrain.core.utils import find_package_resource, json_truncate_arrays

# リージョン限定解析で枠外の着手を禁じる深さ（KataGo avoidMoves の untilDepth）の既定値。
# 1 = root の着手選択だけを枠内に縛る（upstream の選択。大きい値や 2 も試したうえで、
# 通常の解析にはこれが最も自然という判断）。ただし **untilDepth=1 では PV は ply2 以降で
# 枠の外へ出ていける**ので、「PV が局所に留まること自体が答え」になる問い（詰碁のコウ経路
# 検査＝`ai.TSUMEGO_KO_REGION_UNTIL_DEPTH`）では呼び出し側が深い値を指定する。
REGION_AVOID_UNTIL_DEPTH = 1


def region_avoid_moves(board_size, region_of_interest, until_depth=REGION_AVOID_UNTIL_DEPTH):
    """リージョン外の着手を両者に禁じる avoidMoves エントリを返す（pass は禁じない）"""
    size_x, size_y = board_size
    xmin, xmax, ymin, ymax = region_of_interest
    outside = [
        Move((x, y)).gtp()
        for x in range(0, size_x)
        for y in range(0, size_y)
        if x < xmin or x > xmax or y < ymin or y > ymax
    ]
    return [{"moves": outside, "player": player, "untilDepth": until_depth} for player in "BW"]


class BaseEngine:  # some common elements between analysis and contribute engine

    RULESETS_ABBR = [
        ("jp", "japanese"),
        ("cn", "chinese"),
        ("ko", "korean"),
        ("aga", "aga"),
        ("tt", "tromp-taylor"),
        ("nz", "new zealand"),
        ("stone_scoring", "stone_scoring"),
    ]
    RULESETS = {fromkey: name for abbr, name in RULESETS_ABBR for fromkey in [abbr, name]}

    def __init__(self, katrain, config):
        self.katrain = katrain
        self.config = config

    @staticmethod
    def get_rules(ruleset):
        if ruleset.strip().startswith("{"):
            try:
                ruleset = json.loads(ruleset)
            except json.JSONDecodeError:
                pass
        if isinstance(ruleset, dict):
            return ruleset
        return KataGoEngine.RULESETS.get(str(ruleset).lower(), "japanese")

    def advance_showing_game(self):
        pass  # avoid transitional error

    def status(self):
        return ""  # avoid transitional error

    def get_engine_path(self, exe):
        if not exe:
            if kivy_platform == "win":
                exe = "katrain/KataGo/katago.exe"
            elif kivy_platform == "linux":
                exe = "katrain/KataGo/katago"
            else:
                exe = find_package_resource("katrain/KataGo/katago-osx")  # github actions built
                if not os.path.isfile(exe):
                    exe = "katago"  # e.g. MacOS after brewing
        if exe.startswith("katrain"):
            exe = find_package_resource(exe)
        exepath, exename = os.path.split(exe)

        if exepath and not os.path.isfile(exe):
            self.on_error(i18n._("Kata exe not found").format(exe=exe), "KATAGO-EXE")
            return None
        elif not exepath:
            paths = os.getenv("PATH", ".").split(os.pathsep) + ["/opt/homebrew/bin/"]
            exe_with_paths = [os.path.join(path, exe) for path in paths if os.path.isfile(os.path.join(path, exe))]
            if not exe_with_paths:
                self.on_error(i18n._("Kata exe not found in path").format(exe=exe), "KATAGO-EXE")
                return None
            exe = exe_with_paths[0]
        return exe

    def on_error(self, message, code=None, allow_popup=True):
        self.katrain.log(message, OUTPUT_ERROR)


class KataGoEngine(BaseEngine):
    """Starts and communicates with the KataGO analysis engine"""

    PONDER_KEY = "_kt_continuous"
    FULL_BOARD_LEN = 19  # NN バッファの一辺の既定（KataGo の maxBoard*SizeForNNBuffer の既定値）
    READY_LINE = b"ready to begin handling requests"

    # NN バッファの大きさ（spec 2026-12-23-enigma9-speed-design.md）。KataGo は盤の大きさに関係なくバッファの広さぶん
    # 計算するので、小さい盤でも 19路用のままだと 9路で 2.6〜3.3 倍遅い。切り替えには別プロセスの起動が要る
    nn_board_len = FULL_BOARD_LEN  # 動いているプロセスのバッファの一辺
    _standby = None  # 切り替え先として裏で起動しているプロセス
    _standby_len = None  # 同・バッファの一辺（起動の指示から切り替えまでの間だけ None 以外）
    _standby_token = 0  # 準備の世代。進めると準備中のスレッドは自分のプロセスを片付けて降りる
    _standby_failed = ()  # 起動に失敗したバッファの一辺（同じ失敗を繰り返さない）

    def __init__(self, katrain, config):
        super().__init__(katrain, config)

        self.allow_recovery = self.config.get("allow_recovery", True)  # if false, don't give popups
        self.queries = {}  # outstanding query id -> start time and callback
        self.ponder_query = None
        self.query_counter = 0
        self.katago_process = None
        self.base_priority = 0
        self.query_generation = 0
        self.override_settings = {"reportAnalysisWinratesAs": "BLACK"}  # force these settings
        self.analysis_thread = None
        self.stderr_thread = None
        self.write_stdin_thread = None
        self.shell = False
        self.write_queue = queue.Queue()
        # Reentrant because cancellation and pondering helpers reacquire it.
        self.thread_lock = threading.RLock()
        if config.get("altcommand", ""):
            self.command = config["altcommand"]
            self.shell = True
        else:    
            model = find_package_resource(config["model"])
            cfg = find_package_resource(config["config"])
            exe = self.get_engine_path(config.get("katago", "").strip())
            
            if not exe:
                return
                
            # Pass argv directly so paths are not quoted and parsed twice.
            self.command = [exe, "analysis", "-model", model]
            humanlike_model = config.get("humanlike_model", "")
            if humanlike_model:
                human_model_path = find_package_resource(humanlike_model)
                if os.path.isfile(human_model_path):
                    self.command += ["-human-model", human_model_path]
                else:
                    self.katrain.log(f"Human model not found at {human_model_path}", OUTPUT_ERROR)
            self.command += [
                "-config",
                cfg,
                "-override-config",
                f"homeDataDir={os.path.expanduser(DATA_FOLDER)}",
            ]
        self.start()

    def on_error(self, message, code=None, allow_popup=True):
        self.katrain.log(message, OUTPUT_ERROR)
        if self.allow_recovery and allow_popup:
            self.katrain("engine_recovery_popup", message, code)

    def start(self):
        with self.thread_lock:
            self._drain_write_queue()
            try:
                self.katago_process = self._spawn(self._command_for(self.nn_board_len))
            except (FileNotFoundError, PermissionError, OSError) as e:
                self.on_error(i18n._("Starting Kata failed").format(command=self.command, error=e), code="c")
                return  # don't start
            self.analysis_thread = threading.Thread(target=self._analysis_read_thread, daemon=True)
            self.stderr_thread = threading.Thread(target=self._read_stderr_thread, daemon=True)
            self.write_stdin_thread = threading.Thread(target=self._write_stdin_thread, daemon=True)
            self.analysis_thread.start()
            self.stderr_thread.start()
            self.write_stdin_thread.start()

    def _spawn(self, command):
        self.katrain.log(f"Starting KataGo with {command}", OUTPUT_DEBUG)
        startupinfo = None
        if hasattr(subprocess, "STARTUPINFO"):
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW  # stop command box popups on win/pyinstaller
        return subprocess.Popen(
            command,
            startupinfo=startupinfo,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=self.shell,
        )

    def _command_for(self, board_len):
        """NN バッファの一辺を board_len にした起動コマンド。19路（既定）なら従来と同じ引数のまま。"""
        if self.shell or board_len >= self.FULL_BOARD_LEN:
            return self.command
        size = f"maxBoardXSizeForNNBuffer={board_len},maxBoardYSizeForNNBuffer={board_len}"
        return self.command[:-1] + [f"{self.command[-1]},{size}"]  # 末尾は -override-config の値

    def prefer_board_len(self, board_len):
        """これからの対局に合わせて NN バッファの一辺を切り替える（None = 19路）。今と同じ・準備中なら何もしない。

        新しいプロセスを裏で起動し、準備ができてクエリが1本も無い瞬間に差し替える＝それまでは今のプロセスが答えるので、
        待ち時間は増えない。探索の条件（visits・スレッド数）は変えない。
        """
        if self.shell:  # altcommand は引数を足せない
            return
        board_len = min(board_len or self.FULL_BOARD_LEN, self.FULL_BOARD_LEN)
        with self.thread_lock:
            if self.katago_process is None or board_len in self._standby_failed:
                return
            if board_len == (self._standby_len or self.nn_board_len):
                return
            self._cancel_standby()
            if board_len == self.nn_board_len:
                return
            self._standby_len = board_len
            token = self._standby_token
        threading.Thread(target=self._prepare_standby, args=(board_len, token), daemon=True).start()

    def _cancel_standby(self):
        with self.thread_lock:
            self._standby_token += 1
            process, self._standby, self._standby_len = self._standby, None, None
        if process:
            process.terminate()

    def _prepare_standby(self, board_len, token):
        process, ready = None, False
        try:
            process = self._spawn(self._command_for(board_len))
            with self.thread_lock:
                current = token == self._standby_token
                if current:
                    self._standby = process
            if not current:
                process.terminate()
                return
            for line in iter(process.stderr.readline, b""):
                self.katrain.log(line.decode(errors="ignore").strip(), OUTPUT_KATAGO_STDERR)
                if token != self._standby_token:
                    return
                if self.READY_LINE in line:
                    ready = True
                    break
        except OSError as e:
            self.katrain.log(f"Exception in preparing KataGo for {board_len}x{board_len}: {e}", OUTPUT_DEBUG)
        while True:
            with self.thread_lock:
                if token != self._standby_token:
                    return  # 取り消された（プロセスは取り消した側が止めている）
                if not ready:
                    self.katrain.log(f"KataGo for {board_len}x{board_len} did not start, keeping the current one", OUTPUT_ERROR)
                    self._standby_failed = (*self._standby_failed, board_len)
                    self._cancel_standby()
                    return
                if self.katago_process is None:
                    self._cancel_standby()  # 本体が止まった＝切り替え先も要らない
                    return
                if not self.queries and self.write_queue.empty():
                    old, self.katago_process = self.katago_process, process
                    self._standby, self._standby_len = None, None
                    self.nn_board_len = board_len
                    break
            time.sleep(0.005)
        old.terminate()  # 読み取りスレッドは EOF を受けて新しいプロセスを読み始める
        self.katrain.log(f"KataGo switched to the {board_len}x{board_len} NN buffer", OUTPUT_DEBUG)

    def _grow_board_len(self, need_len):
        """今のバッファに入らない一辺 need_len の盤のクエリが来た: その場で入るプロセスに替える（起動が済むまでクエリは待つ）。

        準備中のプロセスに入るならそれを使う（9路の後に 13路の対局を始めた場合など）。無ければ 19路用を起動する。
        """
        with self.thread_lock:
            if self.nn_board_len >= need_len:
                return  # 別のスレッドが先に替えた
            standby, standby_len = self._standby, self._standby_len
            if standby and standby_len >= need_len and standby.poll() is None:
                self._standby_token += 1  # この盤が入るものをもう準備している＝起動し直さず、それを使う
                self._standby = self._standby_len = None
            else:
                self._cancel_standby()
                standby, standby_len = None, self.FULL_BOARD_LEN
            self.query_generation += 1
            self._drain_write_queue()
            self.queries.clear()
            self.ponder_query = None
            self.nn_board_len = standby_len
            old = self.katago_process
            if old is None:
                if standby:
                    standby.terminate()
                return
            try:
                self.katago_process = standby or self._spawn(self._command_for(self.nn_board_len))
            except (FileNotFoundError, PermissionError, OSError) as e:
                self.on_error(i18n._("Starting Kata failed").format(command=self.command, error=e), code="c")
                return
        old.terminate()

    def _drain_write_queue(self):
        """Discard queries that the writer has not dequeued."""
        while True:
            try:
                self.write_queue.get_nowait()
            except queue.Empty:
                return

    def on_new_game(self):
        with self.thread_lock:
            self.base_priority += 1
            self.query_generation += 1
            self._drain_write_queue()
            self.terminate_queries(only_for_node=None)
            self.ponder_query = None
            self.queries.clear()

    def terminate_queries(self, only_for_node=None):
        with self.thread_lock:
            for query_id, (_, _, _, _, node) in list(self.queries.items()):
                if only_for_node is None or only_for_node is node:
                    self.terminate_query(query_id)

    def stop_pondering(self):
        with self.thread_lock:
            pq = self.ponder_query
            self.ponder_query = None
        if pq:
            self.terminate_query(pq["id"], ignore_further_results=False)

    def terminate_query(self, query_id, ignore_further_results=True):
        self.katrain.log(f"Terminating query {query_id}", OUTPUT_DEBUG)

        if query_id is not None:
            self.send_query({"action": "terminate", "terminateId": query_id}, None, None)
            if ignore_further_results:
                with self.thread_lock:
                    self.queries.pop(query_id, None)

    def restart(self):
        with self.thread_lock:
            self.query_generation += 1
            self._drain_write_queue()
            self.queries.clear()
        self.shutdown(finish=False)
        self.start()

    def check_alive(self, os_error="", exception_if_dead=False, maybe_open_recovery=False):
        process = self.katago_process  # snapshot: another thread may clear it
        ok = process is not None and process.poll() is None
        if not ok and exception_if_dead:
            if process:
                code = process.poll()
                if code == 3221225781:
                    died_msg = i18n._("Engine missing DLL")
                else:
                    died_msg = i18n._("Engine died unexpectedly").format(error=f"{os_error} status {code}")
                if code != 1:  # deliberate exit
                    self.on_error(died_msg, code, allow_popup=maybe_open_recovery)
                with self.thread_lock:
                    if self.katago_process is process:
                        self.katago_process = None  # return from threads
            else:
                self.katrain.log(i18n._("Engine died unexpectedly").format(error=os_error), OUTPUT_DEBUG)
        return ok

    def wait_to_finish(self):
        while True:
            with self.thread_lock:
                process = self.katago_process
                if not self.queries:
                    return
            if process is None or process.poll() is not None:
                return
            time.sleep(0.1)

    def shutdown(self, finish=False):
        self._cancel_standby()
        process = self.katago_process
        if finish and process:
            self.wait_to_finish()
        if process:
            with self.thread_lock:
                if self.katago_process is process:
                    self.katago_process = None
            self.katrain.log("Terminating KataGo process", OUTPUT_DEBUG)
            process.terminate()
            self.katrain.log("Terminated KataGo process", OUTPUT_DEBUG)
        if finish is not None:  # don't care if exiting app
            for t in [self.write_stdin_thread, self.analysis_thread, self.stderr_thread]:
                if t:
                    t.join()

    def is_idle(self):
        with self.thread_lock:
            return not self.queries and self.write_queue.empty()

    def queries_remaining(self):
        with self.thread_lock:
            return len(self.queries) + int(not self.write_queue.empty())

    def _read_stderr_thread(self):
        while True:
            process = self.katago_process  # snapshot: check_alive may clear it from another thread
            if process is None:
                return
            try:
                line = process.stderr.readline()
                if line:
                    if b"Uncaught exception" in line or b"what()" in line:  # linux=what
                        msg = f"KataGo Engine Failed: {line.decode(errors='ignore')[9:].strip()}"
                        self.on_error(msg, KATAGO_EXCEPTION)
                        return
                    try:
                        self.katrain.log(line.decode(errors="ignore").strip(), OUTPUT_KATAGO_STDERR)
                    except Exception as e:
                        print("ERROR in processing KataGo stderr:", line, "Exception", e)
                elif not self.check_alive(exception_if_dead=True):
                    return
            except Exception as e:
                self.katrain.log(f"Exception in reading stderr: {e}", OUTPUT_DEBUG)
                return

    def _analysis_read_thread(self):
        while True:
            process = self.katago_process  # snapshot: check_alive may clear it from another thread
            if process is None:
                return
            try:
                line = process.stdout.readline().strip()
                if not line:
                    if not self.check_alive(exception_if_dead=True, maybe_open_recovery=True):
                        return
            except OSError as e:
                self.check_alive(os_error=str(e), exception_if_dead=True, maybe_open_recovery=True)
                return

            if b"Uncaught exception" in line:
                msg = f"KataGo Engine Failed: {line.decode(errors='ignore')}"
                self.on_error(msg, KATAGO_EXCEPTION)
                return
            if not line:
                continue
            try:
                analysis = json.loads(line)
                if "id" not in analysis:
                    self.katrain.log(f"Error without ID {analysis} received from KataGo", OUTPUT_ERROR)
                    continue
                query_id = analysis["id"]
                with self.thread_lock:
                    query = self.queries.get(query_id)
                if query is None:
                    if analysis.get("action") != "terminate":
                        self.katrain.log(
                            f"Query result {query_id} discarded -- recent new game or node reset?", OUTPUT_DEBUG
                        )
                    continue
                callback, error_callback, start_time, next_move, _ = query
                if "error" in analysis:
                    with self.thread_lock:
                        self.queries.pop(query_id, None)
                    if error_callback:
                        error_callback(analysis)
                    elif not (next_move and "Illegal move" in analysis["error"]):  # sweep
                        self.katrain.log(f"{analysis} received from KataGo", OUTPUT_ERROR)
                elif "warning" in analysis:
                    self.katrain.log(f"{analysis} received from KataGo", OUTPUT_DEBUG)
                elif "terminateId" in analysis:
                    self.katrain.log(f"{analysis} received from KataGo", OUTPUT_DEBUG)
                else:
                    partial_result = analysis.get("isDuringSearch", False)
                    if not partial_result:
                        with self.thread_lock:
                            self.queries.pop(query_id, None)
                    time_taken = time.time() - start_time
                    results_exist = not analysis.get("noResults", False)
                    self.katrain.log(
                        f"[{time_taken:.1f}][{query_id}][{'....' if partial_result else 'done'}] KataGo analysis received: {len(analysis.get('moveInfos', []))} candidate moves, {analysis['rootInfo']['visits'] if results_exist else 'n/a'} visits",
                        OUTPUT_DEBUG,
                    )
                    self.katrain.log(json_truncate_arrays(analysis), OUTPUT_EXTRA_DEBUG)
                    try:
                        if callback and results_exist:
                            callback(analysis, partial_result)
                    except Exception as e:
                        self.katrain.log(f"Error in engine callback for query {query_id}: {e}", OUTPUT_ERROR)
                        traceback.print_exc()
                if getattr(self.katrain, "update_state", None):  # easier mocking etc
                    self.katrain.update_state()
            except Exception as e:
                self.katrain.log(f"Unexpected exception {e} while processing KataGo output {line}", OUTPUT_ERROR)
                traceback.print_exc()

    def _write_stdin_thread(self):  # flush only in a thread since it returns only when the other program reads
        while True:
            process = self.katago_process  # snapshot: check_alive may clear it from another thread
            if process is None:
                return
            try:
                query, callback, error_callback, next_move, node, generation = self.write_queue.get(
                    block=True, timeout=0.1
                )
            except queue.Empty:
                continue
            with self.thread_lock:  # bookkeeping only -- the blocking write happens outside the lock
                if generation != self.query_generation:
                    continue
                process = self.katago_process  # 待っている間に差し替わっていることがある（prefer_board_len）
                if process is None:
                    return
                if "id" not in query:
                    self.query_counter += 1
                    query["id"] = f"QUERY:{str(self.query_counter)}"

                ponder = query.pop(self.PONDER_KEY, False)
                if ponder:
                    pq = self.ponder_query or {}
                    # Replace the active pondering query only when its position or settings change.
                    differences = {
                        k: (pq.get(k), query.get(k))
                        for k in (query.keys() | pq.keys()) - {"id", "maxVisits", "reportDuringSearchEvery"}
                        if pq.get(k) != query.get(k)
                    }
                    if differences:
                        self.stop_pondering()
                        query["maxVisits"] = 10_000_000
                        query["reportDuringSearchEvery"] = PONDERING_REPORT_DT
                        self.ponder_query = query
                    else:
                        continue

                terminate = query.get("action") == "terminate"
                if not terminate:
                    self.queries[query["id"]] = (callback, error_callback, time.time(), next_move, node)
                tag = "ponder " if ponder else ("terminate " if terminate else "")
                payload = (json.dumps(query) + "\n").encode()
            # Holding the lock during flush can deadlock against a full stdout pipe.
            self.katrain.log(f"Sending {tag}query {query['id']}: {json.dumps(query)}", OUTPUT_DEBUG)
            try:
                process.stdin.write(payload)
                process.stdin.flush()
            except OSError as e:
                self.katrain.log(f"Exception in writing to katago: {e}", OUTPUT_DEBUG)
                if self.katago_process not in (None, process):
                    continue  # 差し替え前のプロセスへの書き込みだった（中止の指示だけ＝捨ててよい）
                return

    def send_query(self, query, callback, error_callback, next_move=None, node=None):
        with self.thread_lock:
            generation = self.query_generation
            self.write_queue.put((query, callback, error_callback, next_move, node, generation))

    def request_analysis(
        self,
        analysis_node: GameNode,
        callback: Callable,
        error_callback: Optional[Callable] = None,
        visits: int = None,
        analyze_fast: bool = False,
        time_limit=True,
        find_alternatives: bool = False,
        region_of_interest: Optional[List] = None,
        region_until_depth: Optional[int] = None,
        priority: int = 0,
        ponder=False,  # infinite visits, cancellable
        ownership: Optional[bool] = None,
        next_move: Optional[GameNode] = None,
        extra_settings: Optional[Dict] = None,
        include_policy=True,
        report_every: Optional[float] = None,
    ):
        nodes = analysis_node.nodes_from_root
        moves = [m for node in nodes for m in node.moves]
        initial_stones = [m for node in nodes for m in node.placements]
        clear_placements = [m for node in nodes for m in node.clear_placements]
        if clear_placements:  # TODO: support these
            self.katrain.log(f"Not analyzing node {analysis_node} as there are AE commands in the path", OUTPUT_DEBUG)
            return

        if next_move:
            moves.append(next_move)
        if ownership is None:
            ownership = self.config["_enable_ownership"] and not next_move

        if visits is None:
            visits = self.config["max_visits"]
            if analyze_fast and self.config.get("fast_visits"):
                visits = self.config["fast_visits"]

        size_x, size_y = analysis_node.board_size
        if max(size_x, size_y) > self.nn_board_len < self.FULL_BOARD_LEN:
            self._grow_board_len(min(max(size_x, size_y), self.FULL_BOARD_LEN))

        if find_alternatives:
            avoid = [
                {
                    "moves": list(analysis_node.analysis["moves"].keys()),
                    "player": analysis_node.next_player,
                    "untilDepth": 1,
                }
            ]
        elif region_of_interest:
            until_depth = region_until_depth or REGION_AVOID_UNTIL_DEPTH
            avoid = region_avoid_moves((size_x, size_y), region_of_interest, until_depth)
        else:
            avoid = []

        settings = copy.copy(self.override_settings)
        settings["wideRootNoise"] = self.config["wide_root_noise"]
        if time_limit:
            settings["maxTime"] = self.config["max_time"]

        query = {
            "rules": self.get_rules(analysis_node.ruleset),
            "priority": self.base_priority + priority,
            "analyzeTurns": [len(moves)],
            "maxVisits": visits,
            "komi": analysis_node.komi + analysis_node.root.engine_komi_offset,  # 補正は観戦モード専用（既定 0.0）
            "boardXSize": size_x,
            "boardYSize": size_y,
            "includeOwnership": ownership and not next_move,
            "includeMovesOwnership": ownership and not next_move,
            "includePolicy": include_policy,
            "initialStones": [[m.player, m.gtp()] for m in initial_stones],
            "initialPlayer": analysis_node.initial_player,
            "moves": [[m.player, m.gtp()] for m in moves],
            "overrideSettings": {**settings, **(extra_settings or {})},
            self.PONDER_KEY: ponder,
        }
        if report_every is not None:
            query["reportDuringSearchEvery"] = report_every
        if avoid:
            query["avoidMoves"] = avoid
        self.send_query(query, callback, error_callback, next_move, analysis_node)
        analysis_node.analysis_visits_requested = max(analysis_node.analysis_visits_requested, visits)
