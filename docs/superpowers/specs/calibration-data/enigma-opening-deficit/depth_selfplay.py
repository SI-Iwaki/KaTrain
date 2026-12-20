"""「どこまで負けても終局で勝てるか」の自己対局（本体のコードを使い、計測用の切り替えだけを足して katrain_debug.selfplay を呼ぶ）。

使い方: PYTHONIOENCODING=utf-8 PYTHONPATH=. python <このファイル> run --size 19 --arm U=enigma19plus:enigma19plus_opening_deficit_until_move=50,...
計測用の設定キー（接頭辞 enigma13plus_ / enigma19plus_・本体には無い）:
  best_behind  1 なら旧動作（劣勢で勝率の下限とヨセの確保が働き、最善手だけになる）。0（既定）＝今の本体
"""
import os
import sys

os.environ["KIVY_NO_ARGS"] = "1"
import katrain.core.ai as ai



def switch(C):
    C.SETTING_DEFAULTS = {**C.SETTING_DEFAULTS, "best_behind": 0}
    _generate = C._generate_move

    def generate(self):
        self.TRAPS_WHEN_BEHIND = not int(self._setting("best_behind") or 0)
        return _generate(self)

    C._generate_move = generate


switch(ai.Enigma13PlusStrategy)
switch(ai.Enigma19PlusStrategy)

if __name__ == "__main__":
    from katrain_debug import selfplay

    sys.exit(selfplay.main())
