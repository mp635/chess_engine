#!/bin/sh
# Move-generator check against known perft counts, plus a mate-finding check.
set -e
E=./kestrel
fail=0
check() { # fen depth expected
  got=$(printf 'position fen %s\ngo perft %s\nquit\n' "$1" "$2" | $E | sed -n 's/^Nodes searched: \([0-9]*\).*/\1/p')
  if [ "$got" = "$3" ]; then echo "ok   perft $2 = $3"; else echo "FAIL perft $2: got $got want $3 ($1)"; fail=1; fi
}
check "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1" 5 4865609
check "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1" 4 4085603
check "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1" 5 674624
check "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1" 4 422333
check "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8" 4 2103487

best=$(printf 'position fen 6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1\ngo depth 4\n' | $E | grep bestmove)
if [ "$best" = "bestmove a1a8" ]; then echo "ok   finds back-rank mate"; else echo "FAIL mate: $best"; fail=1; fi
best=$(printf 'setoption name Threads value 4\nposition fen 6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1\ngo depth 8\n' | $E | grep bestmove)
if [ "$best" = "bestmove a1a8" ]; then echo "ok   finds back-rank mate with 4 threads"; else echo "FAIL 4 threads: $best"; fail=1; fi
best=$(printf 'position fen 6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1\ngo ponder depth 4\nponderhit\n' | $E | grep bestmove)
case "$best" in "bestmove a1a8"*) echo "ok   ponder then ponderhit plays the mate" ;; *) echo "FAIL ponder: $best"; fail=1 ;; esac
net=$(printf 'setoption name UseNetwork value true\nquit\n' | $E)
case "$net" in *"(built in)"*) echo "ok   built-in network loads" ;; *) echo "FAIL built-in network: $net"; fail=1 ;; esac
see() { # fen move expected (piece values 100/320/330/500/900)
  got=$(printf 'position fen %s\nsee %s\nquit\n' "$1" "$2" | $E | sed -n 's/^see //p')
  if [ "$got" = "$3" ]; then echo "ok   see $2 = $3"; else echo "FAIL see $2: got $got want $3 ($1)"; fail=1; fi
}
see "1k1r4/1pp4p/p7/4p3/8/P5P1/1PP4P/2K1R3 w - - 0 1" e1e5 100
see "1k1r3q/1ppn3p/p4b2/4p3/8/P2N2P1/1PP1R1BP/2K1Q3 w - - 0 1" d3e5 -220
see "4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1" e4d5 100
see "4k3/8/2p5/3p4/4P3/8/8/4K3 w - - 0 1" e4d5 0
see "4k3/8/2p5/3p4/8/8/8/3QK3 w - - 0 1" d1d5 -800
see "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1" e5d6 100

exit $fail
