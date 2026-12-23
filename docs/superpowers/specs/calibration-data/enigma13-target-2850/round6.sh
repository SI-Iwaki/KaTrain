#!/bin/bash
# 確認: 未使用 seed で 2 案 x 24 局（P=0.45）、続けて本命を強めの相手 P=0.7 で 24 局
cd /c/Users/iwaki/Documents/katrain-1.17.1.1/katrain-1.17.1.1
P=enigma13plus; export RESIGN="--resign-model lead --resign-lead 10:35"
Y=${P}_yose_behind_max_loss=0.5
O=OFF3Y=$P:${P}_max_loss=3.0,${P}_opening_deficit_until_move=0,${P}_underdog_until_move=0,$Y
D=DEF2YT=$P:${P}_max_loss=2.0,${P}_target_score=1.0,${P}_opening_deficit_stop=3.0,${P}_opening_deficit_limit=4.0,${P}_underdog_deficit=2.0,$Y
for s in 9100 9106 9112 9118; do
  ( bash experiments/selfplay/e13q/run.sh q28-r6-$s 6 $s 0.45 $O $D; bash experiments/selfplay/e13q/run.sh q28-r6s-$s 6 $s 0.7 $O ) &
  sleep 20
done
wait
