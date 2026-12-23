# tests/test_ai_enigma9.py
"""「難解」戦略 ai:enigma9（9路）/ ai:enigma13（13路）/ ai:enigma19（19路）の純関数テスト（KataGo/Kivy 不要）。"""
import math
import json
from pathlib import Path

import pytest

import katrain
from katrain.core.sgf_parser import Move
from katrain.core.ai import (
    ENIGMA9_HP_BOOK,
    ENIGMA9_JIGO_TARGET,
    ENIGMA9_LOCALITY_SLACK,
    ENIGMA9_LOCALITY_STDDEV,
    ENIGMA9_OWN_RARE_FIND_FADE,
    ENIGMA9_PUNISH_CAP,
    ENIGMA9_W_OWN_RARE,
    Enigma13Strategy,
    Enigma19Strategy,
    Enigma9Strategy,
    enigma9_admissible,
    enigma9_aim_cap,
    enigma9_anchors,
    enigma9_choose,
    enigma9_choose_local,
    enigma9_expected_punish,
    enigma9_hp_lookup,
    enigma9_locality,
    enigma9_net_score,
    enigma9_own_rare_find_gate,
    enigma9_own_rarity_weight,
    enigma9_rarity,
    enigma9_reply_findability,
    enigma9_reply_table,
    enigma9_shortlist,
    enigma9_spending_plan,
    enigma9_verified_metrics,
    enigma9_yose_probe_skippable,
)
from katrain.core.ai import ENIGMA9_FAST_YOSE_MARGIN


def cand(gtp, loss, visits=100, wr=0.5):
    return {"gtp": gtp, "loss": loss, "visits": visits, "wr": wr}


class TestHpLookup:
    def make_policy(self):
        # 9x9: 81 + pass。E5 = coords (4,4) -> idx (9-1-4)*9+4 = 40
        policy = [0.0] * 82
        policy[40] = 0.25   # E5
        policy[72] = 0.03   # A1 = (0,0) -> (8)*9+0
        policy[81] = 0.001  # pass
        policy[0] = -1.0    # A9 相当のどこか非合法（humanPolicy の非合法値）
        return policy

    def test_lookup_coords(self):
        hp = enigma9_hp_lookup(self.make_policy(), (9, 9))
        assert hp("E5") == pytest.approx(0.25)
        assert hp("A1") == pytest.approx(0.03)

    def test_pass_entry(self):
        hp = enigma9_hp_lookup(self.make_policy(), (9, 9))
        assert hp("pass") == pytest.approx(0.001)

    def test_illegal_clamped_to_zero(self):
        hp = enigma9_hp_lookup(self.make_policy(), (9, 9))
        assert hp("A9") == 0.0  # idx 0 は -1 -> クランプ

    def test_no_pass_entry_when_array_short(self):
        hp = enigma9_hp_lookup([0.0] * 81, (9, 9))
        assert hp("pass") == 0.0

    def test_bad_gtp(self):
        hp = enigma9_hp_lookup(self.make_policy(), (9, 9))
        assert hp("Z99") == 0.0


class TestAdmissible:
    def test_filters_best_pass_loss_wr(self):
        candidates = [
            cand("E5", 0.0),            # best -> 除外
            cand("C3", 0.5),            # OK
            cand("D4", 1.5),            # loss > cap -> 除外
            cand("pass", 0.1),          # pass -> 除外
            cand("G7", 0.3, wr=0.2),    # wr < floor -> 除外
            cand("B2", 0.8, wr=None),   # wr 不明は許可
        ]
        pool = enigma9_admissible(candidates, "E5", cap=1.0, min_winrate=0.3)
        assert [c["gtp"] for c in pool] == ["C3", "B2"]

    def test_empty_when_all_filtered(self):
        assert enigma9_admissible([cand("E5", 0.0)], "E5", 1.0, 0.3) == []


class TestShortlist:
    def test_sorted_by_loss_then_visits(self):
        pool = [
            cand("A1", 0.5, visits=50),
            cand("B2", 0.2, visits=10),
            cand("C3", 0.2, visits=90),
            cand("D4", 0.9, visits=999),
        ]
        top = enigma9_shortlist(pool, 3)
        assert [c["gtp"] for c in top] == ["C3", "B2", "A1"]

    def test_k_larger_than_pool(self):
        pool = [cand("A1", 0.5)]
        assert len(enigma9_shortlist(pool, 5)) == 1

    def test_two_tiers_trusted_first(self):
        # 浅い候補（visits < trusted）は生 loss が最安でも第2段に回る
        pool = [
            cand("A1", 0.05, visits=3),    # 浅い・生 loss 最安
            cand("B2", 0.6, visits=40),    # 信用できる
            cand("C3", 0.4, visits=15),    # 信用できる
            cand("D4", 0.1, visits=7),     # 浅い・visits 多め
        ]
        top = enigma9_shortlist(pool, 4)
        assert [c["gtp"] for c in top] == ["C3", "B2", "D4", "A1"]

    def test_shallow_ranked_by_visits(self):
        pool = [
            cand("A1", 0.05, visits=3),
            cand("D4", 0.5, visits=8),
        ]
        top = enigma9_shortlist(pool, 1)
        assert [c["gtp"] for c in top] == ["D4"]


class TestVerifiedMetrics:
    def test_black_perspective_passthrough(self):
        lead, wr = enigma9_verified_metrics(
            {"rootInfo": {"scoreLead": 2.5, "winrate": 0.62}}, "B"
        )
        assert lead == pytest.approx(2.5)
        assert wr == pytest.approx(0.62)

    def test_white_perspective_flipped(self):
        lead, wr = enigma9_verified_metrics(
            {"rootInfo": {"scoreLead": 2.5, "winrate": 0.62}}, "W"
        )
        assert lead == pytest.approx(-2.5)
        assert wr == pytest.approx(0.38)

    def test_missing_values(self):
        assert enigma9_verified_metrics({}, "B") == (None, None)
        assert enigma9_verified_metrics(None, "W") == (None, None)


class TestReplyTable:
    def test_white_perspective_losses(self):
        # scoreLead は常に黒視点。白の応手なので低いほど良い
        infos = [
            {"move": "C3", "scoreLead": -2.0, "visits": 300},  # 白最善（白視点 +2.0）
            {"move": "D4", "scoreLead": 1.0, "visits": 100},   # 白視点 -1.0 -> loss 3.0
            {"move": "E5", "scoreLead": 4.0, "visits": 20},    # 白視点 -4.0 -> loss 6.0
        ]
        replies, best = enigma9_reply_table(infos, "W")
        assert best == "C3"
        losses = {r["gtp"]: r["loss"] for r in replies}
        assert losses["C3"] == pytest.approx(0.0)
        assert losses["D4"] == pytest.approx(3.0)
        assert losses["E5"] == pytest.approx(6.0)

    def test_black_perspective(self):
        infos = [
            {"move": "C3", "scoreLead": 5.0, "visits": 300},
            {"move": "D4", "scoreLead": 3.5, "visits": 100},
        ]
        replies, best = enigma9_reply_table(infos, "B")
        assert best == "C3"
        losses = {r["gtp"]: r["loss"] for r in replies}
        assert losses["D4"] == pytest.approx(1.5)

    def test_shallow_reply_cannot_take_reference(self):
        # 1visit の蜃気楼（白視点 +9.0）が基準を乗っ取ると全応手の損失が
        # かさ上げされる。基準は visits >= ref_min から取り、蜃気楼側の
        # 損失は 0 にクランプされる
        infos = [
            {"move": "C3", "scoreLead": -2.0, "visits": 300},
            {"move": "H8", "scoreLead": -9.0, "visits": 1},   # include からも外れる（< 2）
            {"move": "G2", "scoreLead": -8.0, "visits": 3},   # include はされるが基準ではない
        ]
        replies, best = enigma9_reply_table(infos, "W")
        assert best == "C3"
        losses = {r["gtp"]: r["loss"] for r in replies}
        assert "H8" not in losses
        assert losses["G2"] == pytest.approx(0.0)  # 基準より良く見えても 0 クランプ

    def test_all_shallow_falls_back(self):
        infos = [{"move": "C3", "scoreLead": 0.0, "visits": 3}]
        replies, best = enigma9_reply_table(infos, "W")
        assert best == "C3"
        assert len(replies) == 1

    def test_empty(self):
        assert enigma9_reply_table([], "W") == ([], None)


class TestExpectedPunish:
    def test_weighted_mean(self):
        replies = [
            {"gtp": "C3", "loss": 0.0, "visits": 300},
            {"gtp": "D4", "loss": 4.0, "visits": 100},
        ]
        hp = {"C3": 0.1, "D4": 0.3}.get
        e, cov = enigma9_expected_punish(replies, lambda g: hp(g, 0.0))
        assert cov == pytest.approx(0.4)
        assert e == pytest.approx((0.1 * 0.0 + 0.3 * 4.0) / 0.4)

    def test_punish_cap(self):
        replies = [{"gtp": "D4", "loss": 50.0, "visits": 100}]
        e, cov = enigma9_expected_punish(replies, lambda g: 1.0)
        assert e == pytest.approx(ENIGMA9_PUNISH_CAP)

    def test_zero_coverage(self):
        replies = [{"gtp": "D4", "loss": 3.0, "visits": 100}]
        assert enigma9_expected_punish(replies, lambda g: 0.0) == (0.0, 0.0)


class TestReplyFindability:
    def test_max_hp_among_adequate(self):
        replies = [
            {"gtp": "C3", "loss": 0.0, "visits": 300},   # 十分・hp 0.02
            {"gtp": "D4", "loss": 0.2, "visits": 100},   # 十分・hp 0.4 -> これが見つけやすさ
            {"gtp": "E5", "loss": 5.0, "visits": 100},   # 不十分・hp 0.9 は無関係
        ]
        hp = {"C3": 0.02, "D4": 0.4, "E5": 0.9}
        assert enigma9_reply_findability(replies, lambda g: hp[g]) == pytest.approx(0.4)

    def test_only_hard_reply(self):
        replies = [
            {"gtp": "C3", "loss": 0.0, "visits": 300},
            {"gtp": "E5", "loss": 5.0, "visits": 100},
        ]
        hp = {"C3": 0.01, "E5": 0.9}
        # 唯一の十分な応手 C3 は hp 0.01 = 人間には見えない
        assert enigma9_reply_findability(replies, lambda g: hp[g]) == pytest.approx(0.01)


class TestRarity:
    def test_book_and_above_is_zero(self):
        assert enigma9_rarity(ENIGMA9_HP_BOOK) == 0.0
        assert enigma9_rarity(0.9) == 0.0

    def test_zero_hp_is_one(self):
        assert enigma9_rarity(0.0) == 1.0

    def test_linear_between(self):
        assert enigma9_rarity(ENIGMA9_HP_BOOK / 2) == pytest.approx(0.5)

    def test_none_is_zero(self):
        assert enigma9_rarity(None) == 0.0

    def test_negative_clamped(self):
        assert enigma9_rarity(-1.0) == 1.0


class TestNetScore:
    def test_composition(self):
        # E=2.0, findability=0 (rare=1), own_hp=book (rare=0), loss=0.5
        net = enigma9_net_score(0.5, 2.0, 0.0, ENIGMA9_HP_BOOK)
        assert net == pytest.approx(2.0 + 1.0 + 0.0 - 0.5)

    def test_negative_loss_clamped(self):
        # 最善手の relativePointsLost は負になりうるが加点はしない
        assert enigma9_net_score(-0.3, 0.0, 1.0, 1.0) == pytest.approx(0.0)

    def test_cost_weight_discounts_loss(self):
        # 勝勢の消費モード: 損失 4.0 が cost_weight 0.25 で 1.0 に割り引かれる
        net = enigma9_net_score(4.0, 2.0, 0.0, ENIGMA9_HP_BOOK, cost_weight=0.25)
        assert net == pytest.approx(2.0 + 1.0 + 0.0 - 1.0)

    def test_cost_weight_default_is_full(self):
        assert enigma9_net_score(4.0, 2.0, 0.0, ENIGMA9_HP_BOOK) == pytest.approx(-1.0)

    def test_w_own_zero_ignores_own_hp(self):
        # ヨセ（w_own=0）では自手の hp が 0 でも加点されない
        assert enigma9_net_score(0.0, 0.3, 1.0, 0.0, w_own=0.0) == pytest.approx(0.3)


class TestOwnRareFindGate:
    """応手が自明（find_hp 高）な手の own_rare 減衰（2026-09-01・spec 追記11）。

    実測 game_20260901_180139 move 36: B10 は find_hp 0.983（9段が正解 A10 を
    98.3% で打つ）・E 0.03 なのに own_rare 0.99 だけで net が最善 B5 を上回り、
    0.94 目払って「誰でも正答できる手」に外した。own_rare を find_hp の
    fade_start(0.85)→1.0 線形ランプで減衰させ、この帯だけを塞ぐ
    （find_hp <= 0.85 はビット同一）。
    """

    def test_gate_is_one_at_or_below_fade_start(self):
        assert enigma9_own_rare_find_gate(ENIGMA9_OWN_RARE_FIND_FADE) == 1.0
        assert enigma9_own_rare_find_gate(0.5) == 1.0
        assert enigma9_own_rare_find_gate(0.0) == 1.0

    def test_gate_fades_linearly_to_zero(self):
        assert enigma9_own_rare_find_gate(1.0) == pytest.approx(0.0)
        mid = (ENIGMA9_OWN_RARE_FIND_FADE + 1.0) / 2
        assert enigma9_own_rare_find_gate(mid) == pytest.approx(0.5)

    def test_gate_none_is_one(self):
        assert enigma9_own_rare_find_gate(None) == 1.0

    def test_b10_regression_obvious_reply_loses_to_best(self):
        # 実測 move 36 の数値そのもの: B10 (vloss 0.94, E 0.03, find 0.983,
        # own_hp 0.003) が最善 B5 (vloss 0, E 0.18, find 0.825, own_hp 0.924) に
        # net で勝てなくなる（cost_weight 0.66 = 消費モード）
        b10 = enigma9_net_score(0.94, 0.03, 0.983, 0.003, cost_weight=0.66)
        b5 = enigma9_net_score(0.0, 0.18, 0.825, 0.924, cost_weight=0.66)
        assert b10 < b5

    def test_c11_below_fade_start_is_bit_identical(self):
        # 実測 move 38 の C11 (find 0.715 <= 0.85) は従来式と同値＝本物の罠は変えない
        c11 = enigma9_net_score(0.42, 0.84, 0.715, 0.010, cost_weight=0.82)
        assert c11 == pytest.approx(0.84 + 0.0 + enigma9_rarity(0.010) - 0.82 * 0.42)

    def test_yose_weird_move_still_loses_with_gate_present(self):
        # 既存校正（find 0.828 の帯）はゲート開始点 0.85 より下＝従来とビット同一
        assert enigma9_net_score(0.27, 0.32, 0.828, 0.001) == pytest.approx(
            0.32 + 0.0 + enigma9_rarity(0.001) - 0.27
        )


class TestOwnRarityWeight:
    """ヨセでは「自手の意外さ」を net から外す（2026-08-22・spec 追記6）。"""

    def test_midgame_keeps_full_weight(self):
        assert enigma9_own_rarity_weight(False) == pytest.approx(ENIGMA9_W_OWN_RARE)

    def test_yose_drops_own_rarity(self):
        assert enigma9_own_rarity_weight(True) == 0.0

    def test_yose_choice_falls_back_to_best_move(self):
        # 実測（校正局 move 53・白 lead+5.6）の再現: hp 0.1% の J8 は意外さ項が
        # 消えると最善手 E9 に負ける＝ヨセで「人間が打たない手」を打たなくなる
        w_own = enigma9_own_rarity_weight(True)
        best = enigma9_net_score(0.0, 0.19, 0.891, 0.957, w_own=w_own)
        weird = enigma9_net_score(0.27, 0.32, 0.828, 0.001, w_own=w_own)
        assert weird < best
        # 中盤（従来どおり）では意外さ項が勝ち、外しが成立していたことも押さえる
        w_mid = enigma9_own_rarity_weight(False)
        assert (
            enigma9_net_score(0.27, 0.32, 0.828, 0.001, w_own=w_mid)
            > enigma9_net_score(0.0, 0.19, 0.891, 0.957, w_own=w_mid)
        )


class TestYoseProbeSkippable:
    """盤面監視モードのヨセ: cap が飽和している手番だけ判定クエリ（Probe）を省く。

    実測 2026-08-23（game_20260823_024656.log・9路・監視モード）: ヨセ14手番の lead は
    5.77〜34.48 目で cap は14本とも 1.60＝飽和。この帯では lead をどの精度で測っても
    cap = max_loss なので、Probe（実測 1.1 秒）を省いても採用判断はビット同一になる。
    """

    def test_no_lead_keeps_the_probe(self):
        # 通常解析 root に scoreLead が無い手番はフェイルセーフで従来どおり撃つ
        assert enigma9_yose_probe_skippable(None, 0.2, 1.6) is False

    def test_saturated_lead_skips_the_probe(self):
        # 実測の最小 lead 5.77（余剰 5.57 >= 1.6 + 0.5）
        assert enigma9_yose_probe_skippable(5.77, 0.2, 1.6) is True

    def test_close_endgame_keeps_the_probe(self):
        # 余剰が cap を決める帯（lead がそのまま予算）は精度が要るので省かない
        assert enigma9_yose_probe_skippable(1.5, 0.2, 1.6) is False
        assert enigma9_yose_probe_skippable(0.1, 0.2, 1.6) is False

    def test_margin_is_the_boundary(self):
        # 境界は 余剰 == max_loss + margin（ちょうどは省く側）。ここだけ二進で割り切れる
        # 値を使う＝0.2 等では丸め（2.3 - 0.2 = 2.0999…）で境界ちょうどが評価できない
        assert ENIGMA9_FAST_YOSE_MARGIN == 0.5
        assert enigma9_yose_probe_skippable(2.0, 0.0, 1.5) is True
        assert enigma9_yose_probe_skippable(1.75, 0.0, 1.5) is False
        # 実運用の設定（target=0.2 / max_loss=1.6）でも境界の両側で向きが変わる
        assert enigma9_yose_probe_skippable(2.35, 0.2, 1.6) is True
        assert enigma9_yose_probe_skippable(2.25, 0.2, 1.6) is False

    def test_negative_lead_keeps_the_probe(self):
        # 劣勢（外し予算なし＝最善手で粘る手番）も従来経路のまま
        assert enigma9_yose_probe_skippable(-8.0, 0.2, 1.6) is False


class TestFastYoseLead:
    """通常解析 root からの目差取得は「監視モード × ヨセ sticky」でだけ効く。"""

    def _stub(self, *, in_yose_attrs, score_lead=12.0, **game_attrs):
        import types

        katrain = types.SimpleNamespace(log=lambda *a, **k: None)
        node = types.SimpleNamespace(
            next_player="W", analysis={"root": {"scoreLead": score_lead}}
        )
        game = types.SimpleNamespace(katrain=katrain, current_node=node, **game_attrs)
        s = Enigma9Strategy(game, {})
        return s

    def test_watch_and_yose_uses_root_lead_with_sign(self):
        s = self._stub(in_yose_attrs=True, board_watch_active=True)
        assert s._fast_yose_lead(True, 1) == pytest.approx(12.0)    # 黒番
        assert s._fast_yose_lead(True, -1) == pytest.approx(-12.0)  # 白番＝符号反転

    def test_not_watching_falls_back_to_the_probe(self):
        s = self._stub(in_yose_attrs=True, board_watch_active=False)
        assert s._fast_yose_lead(True, 1) is None
        # 属性そのものが無い環境（バッチ評価・デバッグスタブ）も従来経路
        s = self._stub(in_yose_attrs=True)
        assert s._fast_yose_lead(True, 1) is None

    def test_before_yose_falls_back_to_the_probe(self):
        # ヨセ突入の判定には ownership が要る＝sticky になる前は省けない
        s = self._stub(in_yose_attrs=False, board_watch_active=True)
        assert s._fast_yose_lead(False, 1) is None

    def test_missing_root_lead_is_none(self):
        import types

        katrain = types.SimpleNamespace(log=lambda *a, **k: None)
        node = types.SimpleNamespace(next_player="W", analysis={})
        game = types.SimpleNamespace(
            katrain=katrain, current_node=node, board_watch_active=True
        )
        assert Enigma9Strategy(game, {})._fast_yose_lead(True, 1) is None


class TestYoseSkipsProbeEndToEnd:
    """_generate_move がヨセで実際に Probe を撃たない（＝1.1 秒が消える）ことの確認。

    純関数のテストだけだと「呼び出し側が繋がっていない」バグを取り逃すので、
    generate_move を最後まで通して `_run_query` の発行有無を見る。
    """

    def _strategy(self, *, watch, lead=12.0, depth=40):
        import types

        logs = []
        katrain = types.SimpleNamespace(log=lambda msg, *a, **k: logs.append(str(msg)))
        node = types.SimpleNamespace(
            next_player="W",
            player="B",
            depth=depth,
            move=None,  # locality アンカー計算が読む（相手の直前手なし=root扱い）
            analysis_complete=True,
            analysis={"root": {"scoreLead": -lead}},  # 白番なので黒視点は符号反転
            candidate_moves=[
                {"move": "E5", "pointsLost": 0.0, "relativePointsLost": 0.0, "visits": 900, "winrate": 0.99},
                {"move": "A1", "pointsLost": 0.5, "relativePointsLost": 0.5, "visits": 40, "winrate": 0.98},
            ],
        )
        game = types.SimpleNamespace(
            katrain=katrain,
            current_node=node,
            board_size=(9, 9),
            _enigma9_endgame=True,  # ヨセ sticky（突入判定は済んでいる）
            board_watch_active=watch,
        )
        s = Enigma9Strategy(game, {"enigma9_target_score": 0.2, "enigma9_max_loss": 1.6})
        s.queries = []
        s._run_query = lambda label, **kw: s.queries.append(label)
        s._probe_children = lambda *a, **k: ({}, None)  # humanSL 不在 → 最善手で終了
        return s, logs

    def test_watching_and_saturated_skips_the_probe(self):
        s, logs = self._strategy(watch=True, lead=12.0)
        move, reason = s.generate_move()
        assert s.queries == []                       # 追加クエリ0本
        assert move.gtp() == "E5"
        assert any("probe skipped" in m for m in logs)
        assert s.game.board_watch_probe_warm is False  # 温めも要らない手番

    def test_close_endgame_still_probes(self):
        # 余剰 1.0 目（< max_loss 1.6 + margin 0.5）＝lead がそのまま予算になる帯
        s, logs = self._strategy(watch=True, lead=1.2)
        s.generate_move()
        assert s.queries == ["Probe"]
        assert s.game.board_watch_probe_warm is True   # 次手番ぶんを先読みで温める

    def test_without_watching_nothing_changes(self):
        s, logs = self._strategy(watch=False, lead=12.0)
        s.generate_move()
        assert s.queries == ["Probe"]                  # 監視していない経路は従来どおり
        assert not any("probe skipped" in m for m in logs)


class TestSpendingPlan:
    def test_no_lead_keeps_base(self):
        assert enigma9_spending_plan(None, 2.0, 1.2, 5.0) == (1.2, 1.0, None)

    def test_losing_keeps_base(self):
        cap, cw, budget = enigma9_spending_plan(-3.0, 2.0, 1.2, 5.0)
        assert (cap, cw) == (1.2, 1.0)
        assert budget == pytest.approx(-5.0)

    def test_small_lead_keeps_base(self):
        # budget = 3.0 - 2.0 = 1.0 <= max_loss 1.2 -> 通常モード
        cap, cw, budget = enigma9_spending_plan(3.0, 2.0, 1.2, 5.0)
        assert (cap, cw) == (1.2, 1.0)
        assert budget == pytest.approx(1.0)

    def test_big_lead_relaxes_to_large_cap(self):
        # budget = 30 - 2 = 28 -> cap は large_cap で頭打ち、cost_weight = 1.2/28
        cap, cw, budget = enigma9_spending_plan(30.0, 2.0, 1.2, 5.0)
        assert cap == pytest.approx(5.0)
        assert cw == pytest.approx(1.2 / 28.0)
        assert budget == pytest.approx(28.0)

    def test_moderate_lead_caps_at_budget(self):
        # budget = 5 - 2 = 3 < large_cap 5 -> cap は budget（1手で目標差を割らない）
        cap, cw, budget = enigma9_spending_plan(5.0, 2.0, 1.2, 5.0)
        assert cap == pytest.approx(3.0)
        assert cw == pytest.approx(0.4)

    def test_cost_weight_continuous_at_boundary(self):
        # budget が max_loss と一致する境界で cw は 1.0 へ連続接続する
        # （浮動小数で 3.2-2.0 は 1.2000…2 になるため厳密比較はしない）
        cap, cw, _ = enigma9_spending_plan(3.2, 2.0, 1.2, 5.0)
        assert cap == pytest.approx(1.2)
        assert cw == pytest.approx(1.0)
        cap2, cw2, _ = enigma9_spending_plan(3.21, 2.0, 1.2, 5.0)
        assert cap2 == pytest.approx(1.21, abs=1e-6)
        assert cw2 == pytest.approx(1.2 / 1.21)

    def test_misconfigured_large_cap_never_below_base(self):
        # large_cap < max_loss の誤設定でも cap は max_loss を下回らない
        cap, cw, _ = enigma9_spending_plan(30.0, 2.0, 1.5, 1.0)
        assert cap == pytest.approx(1.5)

    def test_zero_max_loss_keeps_base(self):
        assert enigma9_spending_plan(30.0, 2.0, 0.0, 5.0) == (0.0, 1.0, 28.0)


class TestLocality:
    """own_rare の局所化（2026-08-25・spec enigma-locality §4.1〜4.2）。"""

    def test_zero_stddev_is_one_everywhere(self):
        assert enigma9_locality((0, 0), [(10, 10)], 0.0) == 1.0
        assert enigma9_locality((0, 0), [(10, 10)], -1.0) == 1.0

    def test_no_anchors_is_one(self):
        assert enigma9_locality((3, 3), [], 3.0) == 1.0

    def test_none_coords_is_one(self):
        assert enigma9_locality(None, [(3, 3)], 3.0) == 1.0

    def test_on_anchor_is_one_and_decays_with_distance(self):
        assert enigma9_locality((3, 3), [(3, 3)], 3.0) == pytest.approx(1.0)
        # d=3, σ=3 → exp(-0.5) ≒ 0.607 / d=6 → exp(-2) ≒ 0.135（spec §4.1 の目安）
        assert enigma9_locality((6, 3), [(3, 3)], 3.0) == pytest.approx(math.exp(-0.5))
        assert enigma9_locality((9, 3), [(3, 3)], 3.0) == pytest.approx(math.exp(-2.0))

    def test_two_anchors_take_max_not_mean(self):
        # 盤の反対側にある2点の平均は幻影中心（.claude/rules/ai-core.md）。max なら片方に近ければ 1.0
        assert enigma9_locality((0, 0), [(0, 0), (12, 12)], 3.0) == pytest.approx(1.0)
        assert enigma9_locality((6, 6), [(0, 0), (12, 12)], 3.0) == pytest.approx(math.exp(-0.5 * 72 / 9))

    def test_anchors_from_last_move_and_best(self):
        # 相手の直前手 (x=2, y=3) と最善手 K10（13路: x=9, y=9）
        assert enigma9_anchors((2, 3), "K10") == [(2, 3), (9, 9)]

    def test_anchors_skip_missing_last_move_and_pass(self):
        assert enigma9_anchors(None, "K10") == [(9, 9)]
        assert enigma9_anchors((2, 3), "pass") == [(2, 3)]
        assert enigma9_anchors(None, "pass") == []

    def test_net_score_locality_scales_only_own_rarity(self):
        base = enigma9_net_score(0.2, 1.0, 0.05, 0.0)  # own_hp 0 → own_rare 1.0
        half = enigma9_net_score(0.2, 1.0, 0.05, 0.0, locality=0.5)
        assert base - half == pytest.approx(0.5 * ENIGMA9_W_OWN_RARE)
        # locality=1.0（既定）は従来式とビット同一
        assert enigma9_net_score(0.2, 1.0, 0.05, 0.0, locality=1.0) == base

    def test_defaults_are_off(self):
        assert ENIGMA9_LOCALITY_STDDEV == 0.0
        assert ENIGMA9_LOCALITY_SLACK == 0.3

    def test_best_move_prox_is_one_through_real_anchor_path(self):
        # 最善手はアンカー自身なので prox=1.0 ＝ 局所性 ON でも最善手の net は不変
        anchors = enigma9_anchors((2, 3), "K10")
        assert enigma9_locality(Move.from_gtp("K10").coords, anchors, 3.0) == pytest.approx(1.0)


class TestChoose:
    def entry(self, gtp, net, loss=0.5):
        return {"gtp": gtp, "net": net, "loss": loss}

    def test_deviates_when_challenger_wins(self):
        scored = [self.entry("E5", 1.0, loss=0.0), self.entry("C3", 1.5)]
        chosen = enigma9_choose(scored, "E5", margin=0.0)
        assert chosen["gtp"] == "C3"

    def test_tie_deviates_at_zero_margin(self):
        scored = [self.entry("E5", 1.0, loss=0.0), self.entry("C3", 1.0)]
        assert enigma9_choose(scored, "E5", margin=0.0)["gtp"] == "C3"

    def test_margin_blocks_marginal_challenger(self):
        scored = [self.entry("E5", 1.0, loss=0.0), self.entry("C3", 1.2)]
        assert enigma9_choose(scored, "E5", margin=0.3) is None

    def test_no_best_entry_fails_safe(self):
        assert enigma9_choose([self.entry("C3", 5.0)], "E5", margin=0.0) is None

    def test_no_challengers(self):
        assert enigma9_choose([self.entry("E5", 1.0)], "E5", margin=0.0) is None

    def test_challenger_tie_prefers_cheaper(self):
        scored = [
            self.entry("E5", 0.0, loss=0.0),
            self.entry("C3", 2.0, loss=0.8),
            self.entry("D4", 2.0, loss=0.3),
        ]
        assert enigma9_choose(scored, "E5", margin=0.0)["gtp"] == "D4"



class TestChooseLocal:
    """同点帯タイブレーク（2026-08-25・spec enigma-locality §4.3）。"""

    def entry(self, gtp, net, prox=1.0, loss=0.5):
        return {"gtp": gtp, "net": net, "loss": loss, "prox": prox}

    def test_off_paths_delegate_to_legacy_choose(self):
        scored = [self.entry("E5", 1.0, loss=0.0), self.entry("C3", 1.5, prox=0.1), self.entry("D4", 1.4, prox=1.0)]
        for slack, stddev in [(0.0, 3.0), (0.3, 0.0), (0.0, 0.0), (-1.0, 3.0)]:
            pick, band = enigma9_choose_local(scored, "E5", 0.0, slack, stddev)
            assert pick == enigma9_choose(scored, "E5", 0.0)
            assert pick["gtp"] == "C3" and band == []

    def test_band_prefers_nearest(self):
        # C3 が net 最大だが遠い。D4 は 0.1 劣るだけで近い → 帯 0.3 内なら D4
        scored = [self.entry("E5", 1.0, loss=0.0), self.entry("C3", 1.5, prox=0.1), self.entry("D4", 1.4, prox=1.0)]
        pick, band = enigma9_choose_local(scored, "E5", 0.0, 0.3, 3.0)
        assert pick["gtp"] == "D4"
        assert sorted(c["gtp"] for c in band) == ["C3", "D4"]

    def test_clearly_better_far_trap_survives(self):
        # 帯の外（0.5 差 > slack 0.3）なら遠い罠が残る
        scored = [self.entry("E5", 1.0, loss=0.0), self.entry("C3", 2.0, prox=0.1), self.entry("D4", 1.4, prox=1.0)]
        pick, band = enigma9_choose_local(scored, "E5", 0.0, 0.3, 3.0)
        assert pick["gtp"] == "C3" and [c["gtp"] for c in band] == ["C3"]

    def test_pick_itself_must_beat_best_plus_margin(self):
        # 帯の最大 net（C3 1.5）では代理しない: 近い D4 の net 1.1 が best 1.0 + margin 0.2 に届かなければ None
        scored = [self.entry("E5", 1.0, loss=0.0), self.entry("C3", 1.5, prox=0.1), self.entry("D4", 1.1, prox=1.0)]
        pick, _ = enigma9_choose_local(scored, "E5", 0.2, 0.5, 3.0)
        assert pick is None

    def test_prox_tie_breaks_by_net_then_loss(self):
        scored = [
            self.entry("E5", 1.0, loss=0.0),
            self.entry("C3", 1.5, prox=0.5, loss=0.4),
            self.entry("D4", 1.5, prox=0.5, loss=0.2),
            self.entry("F6", 1.3, prox=0.5),
        ]
        pick, _ = enigma9_choose_local(scored, "E5", 0.0, 0.3, 3.0)
        assert pick["gtp"] == "D4"

    def test_missing_prox_counts_as_one(self):
        scored = [
            self.entry("E5", 1.0, loss=0.0),
            {"gtp": "C3", "net": 1.5, "loss": 0.5},
            self.entry("D4", 1.4, prox=0.3),
        ]
        pick, _ = enigma9_choose_local(scored, "E5", 0.0, 0.3, 3.0)
        assert pick["gtp"] == "C3"

    def test_fail_safes(self):
        assert enigma9_choose_local([self.entry("C3", 5.0)], "E5", 0.0, 0.3, 3.0) == (None, [])
        assert enigma9_choose_local([self.entry("E5", 1.0)], "E5", 0.0, 0.3, 3.0) == (None, [])


class TestLocalitySettings:
    def test_all_enigma_classes_default_locality_off(self):
        for cls in (Enigma9Strategy, Enigma13Strategy, Enigma19Strategy):
            assert cls.SETTING_DEFAULTS["locality_stddev"] == 0.0
            assert cls.SETTING_DEFAULTS["locality_slack"] == 0.3


class TestAimCap:
    """aim_jigo モードの中盤 cap 締め（enigma9_aim_cap）。target は既定 -1.0。"""

    def test_lead_none_fails_safe(self):
        # root lead が取れない手番は None ＝呼び出し側が最善手に倒す
        assert enigma9_aim_cap(None, ENIGMA9_JIGO_TARGET, 1.0) is None

    def test_surplus_tightens_cap(self):
        # lead +0.5・target -1.0 ⇒ 余剰 1.5 だが cap 1.0 が先に効く
        assert enigma9_aim_cap(0.5, -1.0, 1.0) == pytest.approx(1.0)
        # 余剰 0.4 < cap ⇒ 予算で頭打ち＝着手後も target を割らない
        assert enigma9_aim_cap(-0.6, -1.0, 1.0) == pytest.approx(0.4)

    def test_at_or_below_target_returns_zero(self):
        # target 以下（持碁狙いを下回っている）⇒ 0 ＝最善手で維持/挽回
        assert enigma9_aim_cap(-1.0, -1.0, 1.0) == 0.0
        assert enigma9_aim_cap(-3.5, -1.0, 1.0) == 0.0

    def test_spending_cap_still_bounded_by_budget(self):
        # 勝勢時（spending_plan が cap を緩和した後）も budget が上限
        cap, cw, budget = enigma9_spending_plan(3.0, -1.0, 1.0, 5.0)
        assert cap == pytest.approx(4.0) and budget == pytest.approx(4.0)
        assert enigma9_aim_cap(3.0, -1.0, cap) == pytest.approx(4.0)
        # 大勝勢では large_cap(5.0) 側が効き、aim_cap は締めない（budget 21 > cap）
        cap, _, _ = enigma9_spending_plan(20.0, -1.0, 1.0, 5.0)
        assert enigma9_aim_cap(20.0, -1.0, cap) == pytest.approx(5.0)


class TestStrategyRegistration:
    def test_registered(self):
        from katrain.core.ai import STRATEGY_REGISTRY
        from katrain.core.constants import AI_ENIGMA_9

        assert STRATEGY_REGISTRY[AI_ENIGMA_9] is Enigma9Strategy

    def test_enigma13_registered(self):
        from katrain.core.ai import STRATEGY_REGISTRY
        from katrain.core.constants import AI_ENIGMA_13

        assert STRATEGY_REGISTRY[AI_ENIGMA_13] is Enigma13Strategy
        assert issubclass(Enigma13Strategy, Enigma9Strategy)

    def test_enigma19_registered(self):
        from katrain.core.ai import STRATEGY_REGISTRY
        from katrain.core.constants import AI_ENIGMA_19

        assert STRATEGY_REGISTRY[AI_ENIGMA_19] is Enigma19Strategy
        assert issubclass(Enigma19Strategy, Enigma9Strategy)


class TestBoardSizeParametrization:
    """13/19路版は Enigma9Strategy の盤サイズ・設定キー・既定値の差し替えだけであること。"""

    def test_class_attributes(self):
        assert (Enigma9Strategy.BOARD_LEN, Enigma9Strategy.KEY_PREFIX) == (9, "enigma9")
        assert (Enigma13Strategy.BOARD_LEN, Enigma13Strategy.KEY_PREFIX) == (13, "enigma13")
        assert (Enigma19Strategy.BOARD_LEN, Enigma19Strategy.KEY_PREFIX) == (19, "enigma19")
        assert len({Enigma9Strategy.LABEL, Enigma13Strategy.LABEL, Enigma19Strategy.LABEL}) == 3

    def test_same_setting_suffixes(self):
        # 片方にだけ設定を足すと GUI と SETTING_DEFAULTS がずれるのでキー集合を揃える
        assert set(Enigma13Strategy.SETTING_DEFAULTS) == set(Enigma9Strategy.SETTING_DEFAULTS)
        assert set(Enigma19Strategy.SETTING_DEFAULTS) == set(Enigma9Strategy.SETTING_DEFAULTS)

    def test_generate_move_not_overridden(self):
        # 選択パイプラインは共通（サブクラスは既定値の差し替えのみ）
        assert Enigma13Strategy.generate_move is Enigma9Strategy.generate_move
        assert Enigma19Strategy.generate_move is Enigma9Strategy.generate_move


class TestGuiConfigConsistency:
    """SETTING_DEFAULTS・AI_OPTION_VALUES（スライダー候補値）・パッケージ config.json の整合。"""

    @pytest.mark.parametrize(
        "cls,ai_key",
        [
            (Enigma9Strategy, "ai:enigma9"),
            (Enigma13Strategy, "ai:enigma13"),
            (Enigma19Strategy, "ai:enigma19"),
        ],
    )
    def test_defaults_in_gui_options_and_package_config(self, cls, ai_key):
        from katrain.core.constants import AI_OPTION_ORDER, AI_OPTION_VALUES

        config_path = Path(katrain.__file__).parent / "config.json"
        with open(config_path, encoding="utf-8") as f:
            package_ai_conf = json.load(f)["ai"][ai_key]

        expected_keys = {f"{cls.KEY_PREFIX}_{suffix}" for suffix in cls.SETTING_DEFAULTS}
        assert set(package_ai_conf) == expected_keys

        for suffix, default in cls.SETTING_DEFAULTS.items():
            key = f"{cls.KEY_PREFIX}_{suffix}"
            assert package_ai_conf[key] == default, key
            assert key in AI_OPTION_ORDER, key
            if AI_OPTION_VALUES[key] == "bool":
                # チェックボックス（aim_jigo 等）は候補値リストを持たない
                assert isinstance(default, bool), key
                continue
            # 既定値がスライダー候補値に含まれていること（(値, ラベル) 形式も許容）
            plain = [v[0] if isinstance(v, tuple) else v for v in AI_OPTION_VALUES[key]]
            assert default in plain, key


class _RecordingEngine:
    """terminate_queries の呼び出しだけ記録する疑似エンジン。"""

    def __init__(self):
        self.terminated = []

    def terminate_queries(self, only_for_node=None):
        self.terminated.append(only_for_node)


def _strategy_stub(players_info=None, next_player="W", **game_attrs):
    import types

    katrain = types.SimpleNamespace(log=lambda *a, **k: None)
    if players_info is not None:
        katrain.players_info = players_info
    node = types.SimpleNamespace(next_player=next_player)
    game = types.SimpleNamespace(katrain=katrain, current_node=node, **game_attrs)
    return Enigma13Strategy(game, {})


def _player(player_type):
    import types

    return types.SimpleNamespace(player_type=player_type)


class TestPonderGating:
    """着手後先読み（NN キャッシュ温め）は 自分=AI・相手=人間 のときだけ発火する。"""

    def test_applies_only_when_ai_vs_human(self):
        from katrain.core.constants import PLAYER_AI, PLAYER_HUMAN

        s = _strategy_stub({"W": _player(PLAYER_AI), "B": _player(PLAYER_HUMAN)})
        assert s._ponder_applies() is True
        # デバッグスタブ／バッチ評価は両者 human → 発火しない
        s = _strategy_stub({"W": _player(PLAYER_HUMAN), "B": _player(PLAYER_HUMAN)})
        assert s._ponder_applies() is False
        # AI 同士 → エンジンが遊んでいないので発火しない
        s = _strategy_stub({"W": _player(PLAYER_AI), "B": _player(PLAYER_AI)})
        assert s._ponder_applies() is False

    def test_no_players_info_is_off(self):
        assert _strategy_stub(players_info=None)._ponder_applies() is False

    def test_start_ponder_without_probe_is_noop(self):
        # プローブ結果が無い経路（moveInfos なし）ではスレッドすら起こさない
        from katrain.core.constants import PLAYER_AI, PLAYER_HUMAN

        s = _strategy_stub({"W": _player(PLAYER_AI), "B": _player(PLAYER_HUMAN)})
        s._start_ponder("C3", None, "W")
        s._start_ponder("C3", {"clean": {}}, "W")  # 例外なく無視されること


class TestCancelPonder:
    """先読み残骸の掃除（Game.play の相手着手フックと generate 冒頭の保険）。"""

    def test_game_play_hook_cancels_only_on_opponent_move(self):
        import types

        from katrain.core.game import Game

        eng = _RecordingEngine()
        game = types.SimpleNamespace(
            _enigma_ponder=(eng, ["n1", "n2"]), _enigma_ponder_owner="W"
        )
        # 発行者（W）自身の着手では打ち切らない
        Game._cancel_enigma_ponder(game, types.SimpleNamespace(player="W"))
        assert game._enigma_ponder is not None
        assert eng.terminated == []
        # 相手（B）の着手で打ち切り、gen を進める
        Game._cancel_enigma_ponder(game, types.SimpleNamespace(player="B"))
        assert game._enigma_ponder is None
        assert game._enigma_ponder_owner is None
        assert game._enigma_ponder_gen == 1
        assert eng.terminated == ["n1", "n2"]

    def test_game_play_hook_bumps_gen_even_before_worker_fired(self):
        # 相手の応手がワーカーの sim 構築より速いレース: state 未設定でも
        # gen を進めておけば、遅れて発行したワーカー側が gen 不一致で自己回収する
        import types

        from katrain.core.game import Game

        game = types.SimpleNamespace(_enigma_ponder_owner="W")
        Game._cancel_enigma_ponder(game, types.SimpleNamespace(player="B"))
        assert game._enigma_ponder_owner is None
        assert game._enigma_ponder_gen == 1

    def test_game_play_hook_noop_without_owner(self):
        import types

        from katrain.core.game import Game

        game = types.SimpleNamespace()
        Game._cancel_enigma_ponder(game, types.SimpleNamespace(player="B"))  # no raise
        assert getattr(game, "_enigma_ponder_gen", 0) == 0

    def test_strategy_cancel_terminates_and_bumps_generation(self):
        eng = _RecordingEngine()
        s = _strategy_stub(
            players_info=None,
            _enigma_ponder=(eng, ["n"]),
            _enigma_ponder_owner="W",
        )
        s._cancel_ponder()
        assert s.game._enigma_ponder is None
        assert s.game._enigma_ponder_owner is None
        assert eng.terminated == ["n"]
        assert s.game._enigma_ponder_gen == 1
        # 2回目は状態なし＝gen だけ進む
        s._cancel_ponder()
        assert s.game._enigma_ponder_gen == 2


# ---- 着手後の先読み（ponder）の選手・順序・レーン・own 解析の後回し（2026-08-27 追記9） ----
from katrain.core.ai import (  # noqa: E402
    ENIGMA9_CHILD_VISITS,
    ENIGMA9_HP_CHILD_VISITS,
    ENIGMA9_HUMAN_PROFILE,
    ENIGMA9_PONDER_LANES,
    ENIGMA9_PONDER_REPLIES,
    ENIGMA9_PONDER_WAVE2,
    Enigma9Strategy,
    PonderLanes,
    enigma9_ponder_jobs,
    enigma9_ponder_order,
)
from katrain.core.constants import PLAYER_AI, PLAYER_HUMAN, PRIORITY_ENIGMA_PONDER  # noqa: E402
from katrain.core.game import BaseGame, GameNode  # noqa: E402


def _hp_array(size, values):
    """{gtp: hp} → KataGo の humanPolicy フラット配列（末尾 pass・非合法は -1 のまま渡せる）"""
    bx = by = size
    arr = [0.0] * (bx * by + 1)
    for gtp, v in values.items():
        if gtp == "pass":
            arr[-1] = v
            continue
        x, y = Move.from_gtp(gtp).coords
        arr[(by - 1 - y) * bx + x] = v
    return arr


class TestPonderOrder:
    def test_orders_board_points_by_human_policy_and_drops_illegal_and_pass(self):
        hp = _hp_array(9, {"E5": 0.4, "C3": 0.3, "G7": 0.1, "D4": -1.0, "pass": 0.9})
        order = enigma9_ponder_order(hp, (9, 9))
        assert order == ["E5", "C3", "G7"]  # hp 0 の点・非合法点（-1）・pass は温めない

    def test_defaults_match_the_measured_budget(self):
        # 13路実測 148局面: humanSL 全盤順 top-5 62.2%（KataGo visits 順 top-5 47.3%・旧 K1+H2 50.0%）
        assert ENIGMA9_PONDER_REPLIES == 5
        assert ENIGMA9_PONDER_WAVE2 == 2
        assert ENIGMA9_PONDER_LANES == 3


class TestPonderJobs:
    def test_interleaves_wave2_behind_the_next_root(self):
        jobs = enigma9_ponder_jobs(["a", "b", "c", "d", "e"], wave2=2)
        assert jobs == [
            ("root", "a"),
            ("root", "b"),
            ("wave2", "a"),
            ("root", "c"),
            ("wave2", "b"),
            ("root", "d"),
            ("root", "e"),
        ]

    def test_fewer_picks_than_wave2(self):
        assert enigma9_ponder_jobs(["a"], wave2=2) == [("root", "a"), ("wave2", "a")]
        assert enigma9_ponder_jobs([], wave2=2) == []


class TestPonderLanes:
    def test_keeps_at_most_n_jobs_in_flight(self):
        started, dones = [], {}

        def start(job, done):
            started.append(job)
            dones[job] = done

        PonderLanes(["j1", "j2", "j3", "j4"], lanes=2, start=start, cancelled=lambda: False).run()
        assert started == ["j1", "j2"]
        dones["j1"]()
        assert started == ["j1", "j2", "j3"]
        dones["j3"]()
        dones["j2"]()
        assert started == ["j1", "j2", "j3", "j4"]

    def test_stops_issuing_when_cancelled(self):
        started, dones, flag = [], {}, {"c": False}

        def start(job, done):
            started.append(job)
            dones[job] = done

        PonderLanes(["j1", "j2", "j3"], lanes=1, start=start, cancelled=lambda: flag["c"]).run()
        assert started == ["j1"]
        flag["c"] = True
        dones["j1"]()
        assert started == ["j1"]

    def test_synchronous_done_inside_start_does_not_deadlock(self):
        started = []

        def start(job, done):
            started.append(job)
            done()

        PonderLanes(["a", "b", "c"], lanes=1, start=start, cancelled=lambda: False).run()
        assert started == ["a", "b", "c"]


class _PonderEngine:
    def __init__(self):
        self.requests = []
        self.terminated = []

    def request_analysis(self, node, callback=None, error_callback=None, **kwargs):
        self.requests.append({"node": node, "callback": callback, **kwargs})

    def terminate_queries(self, only_for_node=None, lock=True):
        self.terminated.append(only_for_node)

    def check_alive(self, exception_if_dead=False):
        return True


def _ponder_game(watch=False, probe_warm=False):
    """黒 AI が E5 を返す直前（root 局面・相手＝白は人間）。"""
    import types

    katrain = types.SimpleNamespace(
        log=lambda *a, **k: None,
        players_info={"B": _player(PLAYER_AI), "W": _player(PLAYER_HUMAN)},
    )
    game = BaseGame(katrain, move_tree=GameNode(properties={"SZ": 9, "RU": "chinese", "KM": 7.0}))
    engine = _PonderEngine()
    game.engines = {"B": engine, "W": engine}
    game.board_watch_active = watch
    game.board_watch_probe_warm = probe_warm
    return game, engine


_REPLY_HP = {"E4": 0.30, "D4": 0.20, "E6": 0.15, "F5": 0.10, "D6": 0.05, "C3": 0.02}
_ROOT_ANALYSIS = {
    "moveInfos": [
        {"move": g, "order": i, "visits": 50 - i}
        for i, g in enumerate(["D5", "F4", "C4", "G5", "E3", "D3", "F6", "C6", "G3", "B5"])
    ],
    "rootInfo": {"visits": 2000},
}


def _run_ponder(game, engine, gen=0):
    strategy = Enigma9Strategy(game, {})
    probe = {
        "clean": {"moveInfos": [{"move": "D5", "visits": 50}]},
        "hp": {"humanPolicy": _hp_array(9, _REPLY_HP)},
    }
    strategy._ponder_worker(game.current_node, "E5", probe, "B", gen)
    return strategy


def _roots(engine):
    return [r for r in engine.requests if "next_move" not in r and not r.get("ownership")]


class TestPonderWorker:
    def test_wave1_starts_with_the_top_human_replies_under_the_lane_cap(self):
        game, engine = _ponder_game()
        _run_ponder(game, engine)
        roots = _roots(engine)
        # lanes=3: root#1・root#2 と、root#1 の完了を待つ wave2#1（クエリはまだ出ない）
        assert [r["node"].move.gtp() for r in roots] == ["E4", "D4"]
        for r in roots:
            assert r["node"].parent.move.gtp() == "E5"  # 複製ゲーム上で E5 を進めた子
            assert r["node"].move.player == "W"
            assert r["priority"] == PRIORITY_ENIGMA_PONDER
            assert r.get("visits") is None and r.get("ownership") is None  # 実クエリ（config 解決）と同条件
        assert len(engine.requests) == 2
        engine_, nodes = game._enigma_ponder
        assert engine_ is engine and [n.move.gtp() for n in nodes] == ["E4", "D4", "E6", "F5", "D6"]

    def test_root_completion_issues_its_wave2_probes_and_the_next_root(self):
        game, engine = _ponder_game()
        _run_ponder(game, engine)
        _roots(engine)[0]["callback"](_ROOT_ANALYSIS, False)  # root#1（E4）が返った
        wave2 = [r for r in engine.requests if "next_move" in r]
        assert [r["next_move"].gtp() for r in wave2[0::2]] == ["D5", "F4", "C4", "G5", "E3", "D3", "F6", "C6"]
        clean, hp = wave2[0], wave2[1]
        assert clean["node"].move.gtp() == "E4" and clean["next_move"].player == "B"
        assert clean["visits"] == ENIGMA9_CHILD_VISITS and clean["include_policy"] is False
        assert clean["extra_settings"] == {"ignorePreRootHistory": False}
        assert hp["visits"] == ENIGMA9_HP_CHILD_VISITS and hp["include_policy"] is True
        assert hp["extra_settings"] == {"humanSLProfile": ENIGMA9_HUMAN_PROFILE, "ignorePreRootHistory": False}
        assert all(r["priority"] == PRIORITY_ENIGMA_PONDER for r in wave2)
        assert [r["node"].move.gtp() for r in _roots(engine)] == ["E4", "D4", "E6"]  # 空いたレーンに root#3

    def test_cancelled_generation_stops_further_issue(self):
        game, engine = _ponder_game()
        _run_ponder(game, engine)
        game._enigma_ponder_gen = 1  # 相手が着手した
        _roots(engine)[0]["callback"](_ROOT_ANALYSIS, False)
        assert len(engine.requests) == 2

    def test_probe_warm_adds_the_yose_probe_query_per_root(self):
        game, engine = _ponder_game(probe_warm=True)
        _run_ponder(game, engine)
        probes = [r for r in engine.requests if r.get("ownership")]
        assert [r["node"].move.gtp() for r in probes] == ["E4", "D4"]
        assert probes[0]["extra_settings"] == {"ignorePreRootHistory": False, "wideRootNoise": 0.0}
        assert probes[0]["include_policy"] is False and probes[0].get("visits") is None

    def _drain(self, engine, game):
        seen = 0
        while seen < len(engine.requests):
            r = engine.requests[seen]
            seen += 1
            if r["node"] is game.current_node:
                continue  # 本譜ノードの解析（own）は返さなくてよい
            r["callback"](_ROOT_ANALYSIS if "next_move" not in r else {"moveInfos": [], "humanPolicy": []}, False)

    def test_own_node_full_analysis_is_issued_last_in_watch_mode(self):
        game, engine = _ponder_game(watch=True)
        _run_ponder(game, engine)
        played = game.play(Move.from_gtp("E5", player="B"))  # GUI の Game.play が作る本譜ノード
        self._drain(engine, game)
        own = [r for r in engine.requests if r["node"] is played]
        assert len(own) == 1 and own[0]["priority"] == PRIORITY_ENIGMA_PONDER and not own[0].get("analyze_fast")
        assert own[0] is engine.requests[-1]
        assert played in game._enigma_ponder[1]  # 相手の着手で terminate される側に入る

    def test_own_node_analysis_is_not_touched_outside_watch_mode(self):
        game, engine = _ponder_game(watch=False)
        _run_ponder(game, engine)
        played = game.play(Move.from_gtp("E5", player="B"))
        self._drain(engine, game)
        assert not [r for r in engine.requests if r["node"] is played]


class TestPonderWorkerFallback:
    def test_own_node_full_analysis_is_issued_at_once_when_nothing_can_be_warmed(self):
        """Game.play は ponder が armed なら fast 解析しか出さない。ワーカーが温める応手を1本も作れなかった
        （humanPolicy が全部 0＝合法な応手が無い等）ときにフル解析を誰も出さないと、自ノードは fast のまま
        取り残される。監視モードではその場でフル解析を出して従来の挙動に戻す"""
        game, engine = _ponder_game(watch=True)
        played = game.play(Move.from_gtp("E5", player="B"))
        strategy = Enigma9Strategy(game, {})
        probe = {"clean": {"moveInfos": []}, "hp": {"humanPolicy": _hp_array(9, {})}}
        strategy._ponder_worker(played.parent, "E5", probe, "B", 0)
        own = [r for r in engine.requests if r["node"] is played]
        assert len(own) == 1 and not own[0].get("analyze_fast") and own[0]["priority"] == PRIORITY_ENIGMA_PONDER
        assert len(engine.requests) == 1

    def test_no_fallback_analysis_outside_watch_mode(self):
        game, engine = _ponder_game(watch=False)
        played = game.play(Move.from_gtp("E5", player="B"))
        strategy = Enigma9Strategy(game, {})
        probe = {"clean": {"moveInfos": []}, "hp": {"humanPolicy": _hp_array(9, {})}}
        strategy._ponder_worker(played.parent, "E5", probe, "B", 0)
        assert engine.requests == []


# ---- 終局判定（pass が KataGo 最善でなくても人間なら終局している局面）----
from katrain.core.ai import (  # noqa: E402
    _AREA_PASS_MARGIN,
    ENIGMA9_SETTLED_ABS,
    enigma9_board_settled,
    enigma9_human_top,
    enigma9_pass_loss,
    enigma9_terminal_move,
    enigma9_terminal_pass,
)


class TestTerminalHelpers:
    def test_pass_loss_reads_the_pass_candidate(self):
        cands = [
            {"move": "J6", "relativePointsLost": 0.0},
            {"move": "pass", "relativePointsLost": 0.07},
        ]
        assert enigma9_pass_loss(cands) == 0.07
        assert enigma9_pass_loss(cands[:1]) is None
        # policy フォールバック分岐（relativePointsLost が無い dict）は pointsLost
        assert enigma9_pass_loss([{"move": "pass", "pointsLost": 0.3}]) == 0.3

    def test_human_top_returns_board_top_and_pass(self):
        hp = _hp_array(9, {"pass": 0.197, "J6": 0.297, "A1": 0.1, "D4": -1.0})
        assert enigma9_human_top(hp, (9, 9)) == ("J6", pytest.approx(0.297), pytest.approx(0.197))

    def test_human_top_rejects_malformed_arrays(self):
        assert enigma9_human_top(None, (9, 9)) is None
        assert enigma9_human_top([0.5] * 81, (9, 9)) is None  # pass エントリ無し
        assert enigma9_human_top([], (9, 9)) is None

    def test_passes_when_pass_is_cheap_and_human_top(self):
        assert enigma9_terminal_pass(0.07, pass_hp=0.6, top_hp=0.3) is True
        assert enigma9_terminal_pass(-0.2, pass_hp=0.6, top_hp=0.3) is True  # pass のほうが良い評価

    def test_keeps_playing_when_human_prefers_a_board_point(self):
        # 実測 game_20260828_064054 move 57（白 AI・lead +5.65・0目損の候補25手）:
        # pass 3位・損失 0.07 だが 9d は J6 29.7% > pass 19.7% ＝ まだ埋める手が残っている
        assert enigma9_terminal_pass(0.07, pass_hp=0.197, top_hp=0.297) is False

    def test_dame_remaining_never_passes(self):
        # 実測 2026-08-06（13路・ダメ13個）: pass_loss 0.10 でも humanPolicy(pass)=0.0000
        assert enigma9_terminal_pass(0.10, pass_hp=0.0, top_hp=0.4) is False

    def test_margin_is_the_boundary(self):
        assert enigma9_terminal_pass(_AREA_PASS_MARGIN, pass_hp=0.9, top_hp=0.1) is False
        assert enigma9_terminal_pass(_AREA_PASS_MARGIN - 0.01, pass_hp=0.9, top_hp=0.1) is True
        assert enigma9_terminal_pass(None, pass_hp=0.9, top_hp=0.1) is False

    def test_tie_goes_to_pass(self):
        assert enigma9_terminal_pass(0.0, pass_hp=0.4, top_hp=0.4) is True

    def test_board_settled_requires_every_point(self):
        assert enigma9_board_settled([0.97] * 40 + [-0.99] * 41) is True  # 実測 065952 @82+4 の最小 0.97
        assert enigma9_board_settled([0.97] * 80 + [0.0]) is False  # ダメ1点
        assert enigma9_board_settled([0.97] * 80 + [0.6]) is False  # 未決着の群
        assert enigma9_board_settled(None) is False
        assert enigma9_board_settled([]) is False
        assert ENIGMA9_SETTLED_ABS == 0.9

    def test_terminal_move_requires_a_cheap_katago_candidate(self):
        cands = [
            {"move": "A9", "relativePointsLost": 0.0},
            {"move": "J6", "relativePointsLost": 0.02},
            {"move": "C5", "relativePointsLost": 1.3},
            {"move": "pass", "relativePointsLost": 0.07},
        ]
        assert enigma9_terminal_move("J6", cands) == pytest.approx(0.02)
        assert enigma9_terminal_move("C5", cands) is None  # 9d の手でも KataGo が margin 以上の損と読むなら採らない
        assert enigma9_terminal_move("H1", cands) is None  # KataGo が読んでいない手は採らない
        assert enigma9_terminal_move("pass", cands) is None


class TestTerminalEndToEnd:
    """_generate_move が終局帯で難解さの選択に入らないことの確認（呼び出し側の接続テスト）。"""

    def _strategy(self, *, pass_loss, hp, last_move=None, ownership=None):
        import types

        logs = []
        katrain = types.SimpleNamespace(log=lambda msg, *a, **k: logs.append(str(msg)))
        cands = [
            {"move": "J6", "pointsLost": 0.0, "relativePointsLost": 0.0, "visits": 196, "winrate": 0.3},
            {"move": "H1", "pointsLost": 0.01, "relativePointsLost": 0.01, "visits": 150, "winrate": 0.3},
        ]
        if pass_loss is not None:
            cands.append({"move": "pass", "pointsLost": pass_loss, "relativePointsLost": pass_loss, "visits": 179, "winrate": 0.3})
        node = types.SimpleNamespace(
            next_player="W",
            player="B",
            depth=57,
            move=last_move,
            analysis_complete=True,
            analysis={"root": {"scoreLead": -5.65}},
            candidate_moves=cands,
        )
        game = types.SimpleNamespace(
            katrain=katrain,
            current_node=node,
            board_size=(9, 9),
            _enigma9_endgame=True,
            board_watch_active=True,  # 飽和帯＝Probe 省略（このテストの関心外）
        )
        s = Enigma9Strategy(game, {"enigma9_target_score": 0.2, "enigma9_max_loss": 1.6})
        s.queries = []

        def run_query(label, **kw):
            s.queries.append(label)
            return None if ownership is None else {"ownership": ownership, "rootInfo": {"scoreLead": -5.65}}

        s._run_query = run_query
        s.probe_calls = []

        def probe(gtps, player, parent_hp=False):
            s.probe_calls.append((list(gtps), parent_hp))
            return {}, ({"humanPolicy": hp} if (parent_hp and hp is not None) else None)

        s._probe_children = probe
        return s, logs

    def test_passes_when_humansl_top_is_pass(self):
        s, logs = self._strategy(pass_loss=0.07, hp=_hp_array(9, {"pass": 0.6, "J6": 0.3}))
        move, reason = s.generate_move()
        assert move.is_pass
        assert s.probe_calls == [([], True)]  # humanSL を1本（子プローブなし）
        assert any("Terminal" in m and "pass" in m for m in logs)

    def test_plays_the_humansl_finishing_move_instead_of_deviating(self):
        # 9d が J6 を pass より好む → 難解さで H1 を選ばず J6（KataGo 候補・損失 0.0）を打つ
        s, logs = self._strategy(pass_loss=0.07, hp=_hp_array(9, {"pass": 0.197, "J6": 0.297}))
        move, reason = s.generate_move()
        assert move.gtp() == "J6"
        assert s.probe_calls == [([], True)]  # 子プローブ（難解さの採点）に入らない
        assert not any("Deviate" in m for m in logs)

    def test_falls_back_to_best_move_when_humansl_move_is_not_a_cheap_candidate(self):
        s, logs = self._strategy(pass_loss=0.07, hp=_hp_array(9, {"pass": 0.1, "C5": 0.5}))
        move, reason = s.generate_move()
        assert move.gtp() == "J6"  # KataGo 最善手
        assert s.probe_calls == [([], True)]

    def test_opponent_pass_ends_the_game_without_a_query(self):
        s, logs = self._strategy(pass_loss=0.07, hp=None, last_move=Move(None, player="B"))
        move, reason = s.generate_move()
        assert move.is_pass
        assert s.probe_calls == []  # humanSL も撃たない

    def test_opponent_pass_with_settled_board_passes_despite_katago_pass_value(self):
        # 死石が盤に残ると chinese ルールの pass 評価は大損に出る（実測 126 目）が、全点決着ならパス
        s, logs = self._strategy(
            pass_loss=126.0, hp=None, last_move=Move(None, player="B"), ownership=[0.97] * 40 + [-0.99] * 41
        )
        move, reason = s.generate_move()
        assert move.is_pass
        assert s.queries == ["Probe"]  # ownership を1本
        assert s.probe_calls == []  # humanSL も子プローブも撃たない

    def test_opponent_pass_with_unsettled_board_plays_best_move_without_deviation(self):
        s, logs = self._strategy(
            pass_loss=3.0, hp=None, last_move=Move(None, player="B"), ownership=[0.97] * 80 + [0.0]
        )
        move, reason = s.generate_move()
        assert move.gtp() == "J6"  # KataGo 最善手
        assert s.queries == ["Probe"]
        assert s.probe_calls == []  # 難解さの採点に入らない
        assert any("unsettled=1" in m for m in logs)

    def test_opponent_pass_without_ownership_falls_back_to_best_move(self):
        s, logs = self._strategy(pass_loss=3.0, hp=None, last_move=Move(None, player="B"))
        move, reason = s.generate_move()
        assert not move.is_pass
        assert move.gtp() == "J6"

    def test_humansl_unavailable_falls_back_to_best_move(self):
        s, logs = self._strategy(pass_loss=0.07, hp=None)
        move, reason = s.generate_move()
        assert move.gtp() == "J6"
        assert s.probe_calls == [([], True)]

    def test_expensive_pass_leaves_the_normal_path_untouched(self):
        # pass が margin 以上の損 → 終局判定は走らず、従来どおり子プローブ（親 humanSL 込み）へ
        s, logs = self._strategy(pass_loss=3.0, hp=_hp_array(9, {"pass": 0.9}))
        s.generate_move()
        assert s.probe_calls and s.probe_calls[0][0] != []  # 子局面プローブが発行されている
        assert not any("Terminal" in m for m in logs)

    def test_no_pass_candidate_leaves_the_normal_path_untouched(self):
        s, logs = self._strategy(pass_loss=None, hp=_hp_array(9, {"pass": 0.9}))
        s.generate_move()
        assert s.probe_calls and s.probe_calls[0][0] != []
        assert not any("Terminal" in m for m in logs)
