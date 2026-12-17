#!/bin/bash
# 19路の差し替え10局面を 床 OFF / 0.005 で katrain_debug に掛ける（1局面1起動）
cd "C:/Users/iwaki/Documents/katrain-1.17.1.1/katrain-1.17.1.1"
S="docs/superpowers/specs/calibration-data/enigma-natural-floor"
OUT="$S/swaps_out"
mkdir -p "$OUT"
run() {
  local game=$1 d=$2 loc=$3 floor=$4
  local f="$OUT/${game}_d${d}_f${floor}.txt"
  [ -s "$f" ] && return
  PYTHONIOENCODING=utf-8 python -m katrain_debug --sgf "$S/recon19/$game.sgf" --move "$d" --strategy enigma19plus \
    --settings enigma19plus_locality_stddev=$loc enigma19plus_min_own_hp=$floor --output text > "$f" 2>&1
  echo "done $game d$d floor $floor"
}
for floor in 0.0 0.005 0.01 0.02; do
  for d in 52 146 152; do run game_20261217_011552 $d 3.0 $floor; done
  for d in 65 73 77 147 157 161 163; do run game_20261217_122129 $d 4.0 $floor; done
done
echo ALLDONE
