#!/usr/bin/env python3
"""Checks the puzzle scoring rule in puzzles.py without an engine."""
import os
import sys

import chess

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from puzzles import solved


def player(*moves):
    it = iter(moves)
    return lambda board: chess.Move.from_uci(next(it))


back_rank = "6k1/5ppp/8/8/8/8/5PPP/RR4K1 b - - 0 1"  # after g8h8, both Ra8 and Rb8 mate
assert solved(back_rank, ["g8h8", "a1a8"], player("a1a8"))
assert solved(back_rank, ["g8h8", "a1a8"], player("b1b8")), "any mate solves the puzzle"
assert not solved(back_rank, ["g8h8", "a1a8"], player("a1a7"))
start = chess.STARTING_FEN  # a longer line: our moves e7e5 and b8c6, opponent's replies in between
assert solved(start, ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5"], player("e7e5", "b8c6"))
assert not solved(start, ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5"], player("e7e5", "g8f6"))
print("ok   puzzle scoring")
