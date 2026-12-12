#!/bin/sh
# SPRT match: is NEW stronger than OLD? Same hardware, time control, hash and openings for both;
# every opening is played twice with colours reversed. Stops when the test accepts H0 or H1.
#   benchmarks/sprt.sh NEW OLD [elo0] [elo1]      (normalized Elo bounds, default 0 10)
# Needs fastchess (github.com/Disservin/fastchess) and an opening suite, e.g. 8moves_v3.pgn from
# github.com/official-stockfish/books. Override with FASTCHESS=, BOOK=, TC=, CONC=, OUT=.
# NEW_OPTS= / OLD_OPTS= add UCI options to one side, e.g. NEW_OPTS=option.EvalFile=/path/kestrel.nnue
set -e
NEW=$1 OLD=$2
[ -x "$NEW" ] && [ -x "$OLD" ] || { echo "usage: $0 NEW OLD [elo0] [elo1]"; exit 2; }
OUT=${OUT:-sprt-$(date +%Y%m%d-%H%M%S)}
"${FASTCHESS:-fastchess}" \
  -engine cmd="$NEW" name=new $NEW_OPTS -engine cmd="$OLD" name=old $OLD_OPTS \
  -each tc="${TC:-5+0.05}" option.Hash=16 option.OwnBook=false \
  -openings file="${BOOK:-8moves_v3.pgn}" format=pgn order=random -repeat \
  -rounds 4000 -concurrency "${CONC:-4}" -recover \
  -sprt elo0="${3:-0}" elo1="${4:-10}" alpha=0.05 beta=0.1 model=normalized \
  -pgnout file="$OUT.pgn" > "$OUT.log" 2>&1
grep -E "Elo|LLR|Games" "$OUT.log" | tail -4
