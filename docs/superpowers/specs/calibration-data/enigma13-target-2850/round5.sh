#!/bin/bash
# round4 と同じ条件・同じ seed: 現行設定（基準）、浅い劣勢演出＋損3、浅い劣勢演出＋損2＋目標差1
cd /c/Users/iwaki/Documents/katrain-1.17.1.1/katrain-1.17.1.1
P=enigma13plus; export RESIGN="--resign-model lead --resign-lead 10:35"
D=${P}_opening_deficit_stop=3.0,${P}_opening_deficit_limit=4.0,${P}_underdog_deficit=2.0,${P}_yose_behind_max_loss=0.5
for s in 9000 9006 9012 9018; do
  bash experiments/selfplay/e13q/run.sh q28-r5-$s 6 $s 0.45 CUR=$P DEF3Y=$P:${P}_max_loss=3.0,$D DEF2YT=$P:${P}_max_loss=2.0,${P}_target_score=1.0,$D &
  sleep 20
done
wait
