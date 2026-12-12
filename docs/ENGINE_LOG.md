# Engine change log

Every engine change is tested on its own against the version before it. A change is kept only when an SPRT
match accepts it. Results are copied here from the fastchess output; nothing is estimated.

**Test conditions** (all SPRT runs unless noted): fastchess, 5 s + 0.05 s per game, Hash 16 MB, 1 thread,
own book off, openings from `8moves_v3.pgn` played twice with colours reversed, 4 games at a time on a
4-core cloud VM. SPRT on normalized Elo with bounds [0, 10], α = 0.05, β = 0.10.
Script: [benchmarks/sprt.sh](../benchmarks/sprt.sh).

`bench` = node count of the built-in fixed-depth benchmark; it changes whenever search behaviour changes.

## Baseline: v1.1.0

bench 918529.

Gauntlet against Stockfish 19 with `UCI_LimitStrength`, 8 s + 0.08 s, 200 games per opponent, Kestrel's
own book was **on** (it could leave the 8-move openings through its book):

| Opponent | Score | W / D / L | Elo diff (95%) |
|---|---|---|---|
| SF `UCI_Elo` 1500 | 98.8% | 197 / 1 / 2 | too lopsided to measure |
| SF `UCI_Elo` 1900 | 94.0% | 187 / 2 / 11 | +478 (+397 … +617) |
| SF `UCI_Elo` 2300 | 80.8% | – | +249 ± 62 |
| SF `UCI_Elo` 2700 | 41.0% | – | −63 ± 43 |

Combined from the last two: about 2610 ± 35 on Stockfish's `UCI_Elo` scale at this time control.

## Audit of v1.1.0 (checked against the code)

| Finding | Status |
|---|---|
| qsearch stands pat while in check and only tries captures, so it cannot see mates or quiet evasions | patch 1 |
| qsearch never generates quiet (non-capture) promotions | patch 1 |
| Captures are ordered by MVV-LVA only; losing captures are tried before killers and quiet moves | patch 2 (SEE) |
| qsearch searches losing captures | patch 2 (SEE) |
| Transposition table always replaces the entry | planned: depth-preferred + aging |
| Futility pruning and late-move pruning skip quiet moves before knowing whether they give check | planned test |
| Time management: stops starting new iterations after half the allotted time; no instability-based extension | planned |
| Mate scores in the TT are stored relative to the node (correct) | ok |
| Null move is skipped without non-pawn material (zugzwang guard) | ok |
| Internal iterative reduction (depth − 1 without a hash move) | already present |
| Repetition: two-fold inside the search counts as a draw, checks only back to the last irreversible move | ok |

## Patches

### 1. qsearch: check evasions, mate detection, quiet promotions

*Hypothesis:* standing pat in check hides mates and defensive resources at the horizon; searching all
evasions when in check (and returning a mate score when there are none) fixes tactical errors.
Underpromotions are left to the main search; quiet queen promotions are added to qsearch.

bench 952917. perft and mate tests pass.

SPRT vs v1.1.0: **H0 accepted — rejected and reverted.** 1100 games, +303 =448 −349, score 47.9%,
Elo −14.5 ± 15.1 (nElo −19.9 ± 20.5), pentanomial [48, 143, 198, 129, 32], LLR −2.26.

Likely reason (not tested yet): without a TT probe or SEE in qsearch, searching every evasion when in check
makes qsearch much larger, and the extra nodes cost more than the tactics they find at this time control.
To retry later, on top of SEE and with evasions limited (e.g. only at the first qsearch ply).

### 2. SEE: ordering and qsearch pruning

*Hypothesis:* trying losing captures after the quiet moves, and skipping them in qsearch, saves nodes
without missing tactics.

Static exchange evaluation by the swap algorithm, with x-rays found by removing pieces from the board.
Six SEE unit tests in `test.sh`. Rebuilt on v1.1.0 after patch 1 was rejected: bench 593285 (−35% nodes at
the same depth).

SPRT vs v1.1.0: **H1 accepted — kept.** 636 games, +219 =281 −136, score 56.5%, Elo +45.6 ± 20.1
(nElo +62.1 ± 27.0), pentanomial [16, 53, 119, 92, 38], LLR 2.89.
An SPRT that stops early tends to overstate the gain; the true value is likely toward the lower end of the
interval. The final comparison at the end of the series will re-measure all kept changes together.

### 3–6. Queued (each SPRT vs the SEE baseline, one change at a time)

| # | Change | Hypothesis | Bench |
|---|---|---|---|
| 3 | qsearch check evasions (no stand-pat in check, all evasions, mate score) | SEE now keeps qsearch small enough that correct check handling pays for its nodes | 709736 |
| 4 | TT buckets of 2, replace the shallower or older entry | deep entries survive longer, fewer re-searches | 606791 |
| 5 | Soft/hard time limits; soft scaled 0.6–1.8× by best-move stability and score drops | time goes to unclear positions instead of stable ones | 593285 (fixed depth: unchanged) |
| 6 | Countermove heuristic (after killers) | better quiet ordering, fewer nodes | 575345 |

### 3. qsearch check evasions, retried on SEE — rejected

SPRT vs SEE baseline: **H0 accepted — reverted.** 814 games, +222 =320 −272, score 46.9%, Elo −21.4 ± 17.8
(nElo −28.8 ± 23.9), pentanomial [42, 104, 145, 94, 22], LLR −2.27.
Second failure of the same idea (patch 1: −14.5). The +20% nodes at fixed depth cost more than the tactics
it finds at 5+0.05. Not retried unless a TT probe in qsearch first makes the extra evasion nodes cheap.

### 4. TT buckets of 2 — rejected

SPRT vs SEE baseline: **H0 accepted — reverted.** 2606 games, +751 =1074 −781, score 49.4%, Elo −4.0 ± 9.8
(nElo −5.4 ± 13.3), pentanomial [105, 315, 479, 313, 91], LLR −2.25.
No measurable effect: with 16 MB at 5+0.05 the table rarely fills, so replacement seldom matters.
Worth re-testing only at longer time controls or smaller hash, where it would be visible.

### 5. Soft/hard time limits — kept

soft = (t/30 + 3/4·inc)/2 (same point where 1.1.0 stopped starting iterations), scaled per iteration:
×0.6 after 4 iterations with the same best move, ×0.85 after 2, ×1.0 after 1, ×1.4 when it just changed,
+0.4 when the score fell more than 30 cp. hard = min(5·soft, t/3) − 30 ms (1.1.0 aborted at 2·soft).
movetime: hard = movetime − 30 ms, soft = hard/2.

SPRT vs SEE baseline: **H1 accepted — kept.** 360 games, +141 =159 −60, score 61.3%, Elo +79.5 ± 25.5
(nElo +116.3 ± 35.9), pentanomial [4, 24, 62, 67, 23], LLR 2.92. No time losses.
Most of the gain is likely that 1.1.0 aborted many started iterations at its single limit and wasted them.
Early stop at 360 games: the true gain is likely toward the low end of the interval.

### 6. Countermove heuristic — not kept

Re-based on the time-management version (`k_time`) once that was accepted. SPRT stopped at the 8000-game
cap without a decision: +2232 =3582 −2186, score 50.3%, Elo +2.0 ± 5.5 (nElo +2.8 ± 7.6), pentanomial
[275, 967, 1484, 985, 289], LLR −1.49. Any gain is below what 8000 games at 5+0.05 can show; not kept, since it
adds code for no measured benefit. Bench with it: 575345 (−3% nodes).

## Neural network (NNUE)

### n1: 768 → 128×2 → 1, 2.15M Lichess eval-database positions — rejected

Trained 30 epochs on CPU, about 33 s per epoch. Validation loss 0.0140 and test loss 0.0140; the
hand-written evaluation scores 0.0235 on the same kind of positions. The engine's integer arithmetic matches
the trainer exactly, checked on 358 positions. During a search, the incrementally updated hidden layer matched
a full recount at every evaluation. Speed is about the same as the hand-written evaluation (≈ 950k nodes/s).

SPRT, network vs hand-written evaluation (same binary): **H0 accepted.** 146 games, +25 =9 −112,
Elo −239 ± 68, LLR −2.29.

Cause, measured on 1,500 positions from this match's own games, labelled by Stockfish at 20k nodes:

| Evaluation | Loss on positions from Kestrel's games |
|---|---|
| hand-written | 0.0167 |
| network n1 | 0.0475 |

The Lichess database holds positions people chose to analyse. Positions met inside a search look different,
and there the network is three times worse. Next: train on positions from Kestrel's own self-play, labelled by
Stockfish (`learn.py selfplay`).
