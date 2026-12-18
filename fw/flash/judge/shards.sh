#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# shards.sh JUDGE N LIMIT [ARGS...]: the judge in up to N processes, each taking the next scenario (or block, or seed)
# no other has taken (--claim DIR), each under LIMIT seconds; one log per process beside the judge
# (JUDGE.shardK.log), the failure lines and the totals printed at the end; exit 1 when a process failed, ran out of
# time or crashed, or when the processes together judged no case (a run over nothing is no pass).
# On a shared host: SHARDS_BUDGET=TOTAL and SHARDS_OTHERS="name ..." (process names, pgrep -x; or "busy": every
# process of this user at 50 % CPU or more that is not the judge, whatever its name) start the processes
# one by one while the others' and ours together stay below TOTAL (looked at every 30 s); no new one once any has
# ended (the claims are used up then).
judge=$1; n=$2; limit=$3; shift 3
claim="$judge.claim"
rm -rf "$claim"; mkdir -p "$claim"
rm -f "$judge".shard*.log
k=0
start() {
    ( timeout "$limit" "$judge" --claim "$claim" "$@" > "$judge.shard$k.log" 2>&1; echo "exit $?" >> "$judge.shard$k.log" ) &
    k=$((k + 1))
}
if [ -z "$SHARDS_BUDGET" ]; then
    while [ $k -lt $n ]; do start "$@"; done
else
    while [ $k -lt $n ]; do
        ended=0
        for f in "$judge".shard*.log; do [ -f "$f" ] && grep -q '^exit ' "$f" && ended=1; done
        [ $ended = 1 ] && break
        others=0
        me=$(basename "$judge" | cut -c1-15)
        if [ "$SHARDS_OTHERS" = busy ]; then
            # every process of this user busy over its life (CPU >= 50 %) that is not ours: any session's runs
            others=$(ps -u "$(id -un)" -o pcpu=,comm= | awk -v me="$me" '$1 >= 50 && $2 != me' | wc -l)
        else
            for p in $SHARDS_OTHERS; do others=$((others + $(pgrep -c -x "$p"))); done
        fi
        mine=$(pgrep -c -x "$me")
        if [ $((others + mine)) -lt "$SHARDS_BUDGET" ]; then
            echo "shards: process $k starts ($others others, $mine of ours)"
            start "$@"
            sleep 2
        else
            sleep 30
        fi
    done
fi
n=$k
wait
bad=0
k=0
while [ $k -lt $n ]; do
    log="$judge.shard$k.log"
    grep -A1 '^  FAIL' "$log"
    grep -E '^[0-9]+ cases, [0-9]+ failed' "$log" | sed "s/^/shard $k: /"
    grep -q '^exit 0$' "$log" || { bad=1; echo "shard $k: $(tail -1 "$log") (log $log)"; }
    k=$((k + 1))
done
grep -h -E '^(figures|         the power)' "$judge".shard*.log | sort -u
cases=$(cat "$judge".shard*.log | sed -n 's/^\([0-9][0-9]*\) cases, [0-9][0-9]* failed$/\1/p' | awk '{s += $1} END {print s + 0}')
echo "shards: $cases cases in $n processes"
[ "$cases" -gt 0 ] || { bad=1; echo "shards: no case judged"; }
[ $bad = 0 ] && echo "PASS" || echo "FAIL"
exit $bad
