"""難解＋19路の「序盤を速く打つ」（`enigma19plus_opening_fast_moves`・spec 2026-12-20-enigma-opening-fast-design.md）。

窓の判定と探索数だけを置く。局面の通常解析を減らす `game.py` と、着手決定を減らす `ai.py` が同じ判定を使うため
（`game.py` は `ai.py` を import できない）。
"""

OPENING_FAST_BOARD_LEN = 19
OPENING_FAST_HP_VISITS = 8  # 9段の humanPolicy を取る探索数（root の NN 出力なので探索数で変わらない）
OPENING_FAST_CLEAN_VISITS = 200  # 悪手を落とすためのクリーン解析（従来は config の max_visits）
OPENING_FAST_CHILD_VISITS = 150  # 候補ごとの子局面の検証（従来は ENIGMA9_CHILD_VISITS＝500）
OPENING_FAST_IDLE_SECONDS = 0.3  # 探索の補充を始める前に、エンジンが空いているのを確かめる時間


def opening_fast_window(fast_moves, handoff_moves, board_size, depth, n_setup):
    """速く打つ手番か。9段に任せる手番（depth < handoff_moves）のうち、対局の最初の fast_moves 手だけ（0・None は OFF）。

    n_setup は root の置き石の数＝盤面監視が取り込んだ石も手数に数える（途中から取り込んだ局は自然に窓の外になる）。
    任せていない手番は罠を探すので、通常解析の候補の損が要る＝探索を減らさない。
    """
    fast_moves = int(fast_moves or 0)
    return (
        fast_moves > 0
        and tuple(board_size) == (OPENING_FAST_BOARD_LEN, OPENING_FAST_BOARD_LEN)
        and depth + n_setup < fast_moves
        and depth < int(handoff_moves or 0)
    )
