#!/bin/bash
# 最終候補 3 案 x 24 局（新しい seed）。投了は実戦の 2600 以上の投了局面の目差に合わせた lead 10:35、P=0.45（機械らしい口座を除いた再較正）
cd /c/Users/iwaki/Documents/katrain-1.17.1.1/katrain-1.17.1.1
P=enigma13plus; export RESIGN="--resign-model lead --resign-lead 10:35"
Y=${P}_yose_behind_max_loss=0.5
O=${P}_opening_deficit_until_move=0,${P}_underdog_until_move=0
D=${P}_opening_deficit_stop=3.0,${P}_opening_deficit_limit=4.0,${P}_underdog_deficit=2.0
for s in 9000 9006 9012 9018; do
  bash experiments/selfplay/e13q/run.sh q28-r4-$s 6 $s 0.45 OFF2Y=$P:${P}_max_loss=2.0,$O,$Y OFF3Y=$P:${P}_max_loss=3.0,$O,$Y DEF2Y=$P:${P}_max_loss=2.0,$D,$Y &
  sleep 20
done
wait
