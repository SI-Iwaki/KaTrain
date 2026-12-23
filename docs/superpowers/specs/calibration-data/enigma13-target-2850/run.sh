#!/bin/bash
# usage: run.sh <label> <pairs> <seed-base> <filter-prob> <arm>...   相手: proyear_2023＋3 目超の悪手を確率 P で除外
cd /c/Users/iwaki/Documents/katrain-1.17.1.1/katrain-1.17.1.1
export KIVY_NO_ARGS=1 PYTHONIOENCODING=utf-8
label=$1; pairs=$2; seed=$3; fp=$4; shift 4
arms=(); for a in "$@"; do arms+=(--arm "$a"); done
exec python -m katrain_debug.selfplay run --size 13 --pairs $pairs --seed-base $seed --ranks ${RANK:-proyear_2023} --opp-max-loss ${ML:-3} --opp-filter-prob $fp ${RESIGN:---resign-model length} --config "${CFG:-experiments/selfplay/e13q/config-base.json}" --allow-concurrent --label "$label" "${arms[@]}" $EXTRA > experiments/selfplay/e13q/$label.console.txt 2>&1
