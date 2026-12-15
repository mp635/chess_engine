#!/usr/bin/env python3
"""Puzzle test: Kestrel solves puzzles from the Lichess puzzle database (CC0) offline, scored by rating band.

    curl -sL https://database.lichess.org/lichess_db_puzzle.csv.zst | zstd -dc | python3 benchmarks/puzzles.py -
    python3 benchmarks/puzzles.py puzzles.csv --per-band 200 --nodes 100000 --option EvalFile=/path/net.nnue
    python3 benchmarks/puzzles.py puzzles.csv --option UseNetwork=false     # the hand-written evaluation

The database file is read in order, so the same file and settings always pick the same puzzles.
"""
import argparse
import csv
import math
import sys

import chess
import chess.engine

BANDS = [(0, 1000), (1000, 1500), (1500, 2000), (2000, 2500), (2500, 10000)]


def solved(fen, moves, play):
    """Lichess rules: the first move is the opponent's, then each of our moves must match the solution.
    Any move that checkmates also solves the puzzle."""
    board = chess.Board(fen)
    moves = [chess.Move.from_uci(m) for m in moves]
    board.push(moves[0])
    for i in range(1, len(moves), 2):
        move = play(board)
        board.push(move)
        if board.is_checkmate():
            return True
        if move != moves[i]:
            return False
        if i + 1 < len(moves):
            board.push(moves[i + 1])
    return True


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("csv", help="Lichess puzzle CSV, or - to read it from standard input")
    p.add_argument("--engine", default="./kestrel")
    p.add_argument("--nodes", type=int, default=100000, help="search per move; fixed nodes keep runs repeatable")
    p.add_argument("--per-band", type=int, default=200, help="puzzles per rating band")
    p.add_argument("--option", action="append", default=[], help="UCI option as Name=Value; repeatable")
    a = p.parse_args()

    engine = chess.engine.SimpleEngine.popen_uci(a.engine)
    opts = {"OwnBook": False, **dict(o.split("=", 1) for o in a.option)}
    engine.configure({k: v for k, v in opts.items() if k in engine.options})
    limit = chess.engine.Limit(nodes=a.nodes)
    count = {b: [0, 0] for b in BANDS}
    f = sys.stdin if a.csv == "-" else open(a.csv, newline="")
    try:
        for row in csv.DictReader(f):
            band = next(b for b in BANDS if b[0] <= int(row["Rating"]) < b[1])
            if count[band][1] >= a.per_band:
                if all(c[1] >= a.per_band for c in count.values()):
                    break
                continue
            game = row["PuzzleId"]  # a new game per puzzle, so no hash entries carry over
            count[band][0] += solved(row["FEN"], row["Moves"].split(),
                                     lambda b: engine.play(b, limit, game=game).move)
            count[band][1] += 1
            done = sum(c[1] for c in count.values())
            if done % 100 == 0:
                print(f"{done} puzzles", file=sys.stderr, flush=True)
    finally:
        engine.quit()

    print(f"engine {a.engine}, {a.nodes} nodes per move, options {opts}")
    print(f"{'rating':<11} {'solved':>7} {'puzzles':>8}  score  (95% range)")
    rows = [(f"{lo}-{hi - 1}" if hi < 10000 else f"{lo}+", *count[(lo, hi)]) for lo, hi in BANDS]
    rows.append(("all", sum(c[0] for c in count.values()), sum(c[1] for c in count.values())))
    for name, ok, n in rows:
        if n:  # Wilson interval: stays sensible at 0% and 100%, unlike p ± 1.96·sd
            p, z = ok / n, 1.96
            mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
            lo, hi = (mid - half) / (1 + z * z / n), (mid + half) / (1 + z * z / n)
            print(f"{name:<11} {ok:>7} {n:>8}  {100 * p:5.1f}%  ({100 * lo:.1f}–{100 * hi:.1f})")


if __name__ == "__main__":
    main()
