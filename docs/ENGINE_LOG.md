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

### n2: same layout, Lichess eval-database plus 1.45M self-play positions — rejected

- **Data:** dataset v2 had 3.13M positions, phase-balanced. They came from the Lichess eval database plus
  15,000 Kestrel self-play games, which gave 1.45M positions labelled by Stockfish at 10k nodes.
- **Training:** 30 epochs on CPU, about 46 s per epoch, resumed twice after the container restarted.
  Validation loss 0.0120 and test loss 0.0120. The engine and trainer agree on all 358 check positions.

SPRT, network vs hand-written evaluation (same binary): **H0 accepted.** 458 games, +160 =70 −228,
Elo −52 ± 30, LLR −2.27. Pentanomial [59, 33, 82, 27, 28].

Measured on 1,500 positions from this match's games, labelled by Stockfish at 20k nodes:

| Evaluation | Loss on positions from Kestrel's games |
|---|---|
| hand-written | 0.0157 |
| network n1 | 0.0253 |
| network n2 | 0.0260 |

- **Result:** n2 plays about 190 Elo better than n1, yet on these positions its loss is no better.
- **Reading:** the network has not caught up with the hand-written evaluation where it matters. Its loss on
  game positions is twice its test loss, so 128 hidden units trained on 3M positions are not yet enough.
- **Next:**
  - more data: the eval database has far more positions than the 3M sampled;
  - self-play where the network itself plays (`--evalfile`), so it sees the positions it steers into;
  - then try 256 hidden units.

### n3: same layout, 7.9M positions, self-play partly played by n2 — rejected, closer again

- **Data:** dataset v3 had 7.9M positions, 2.5× n2's: endgame 3.64M, opening 2.47M, middlegame 1.80M. The
  pool was 9.0M Lichess eval-database positions, plus 2.03M self-play positions. Of those, 0.59M came from
  6,000 new games in which n2 played.
- **Training:** 30 epochs on CPU, about 125 s per epoch. Validation loss 0.0122 and test loss 0.0122. The
  engine and trainer agree on all 358 check positions.

SPRT, network vs hand-written evaluation (same binary): **H0 accepted.** 692 games, +265 =100 −327,
Elo −31 ± 23, LLR −2.26. Pentanomial [72, 51, 137, 39, 47].

Measured on 1,500 positions from this match's games, labelled by Stockfish at 20k nodes:

| Evaluation | Loss on positions from Kestrel's games |
|---|---|
| hand-written | 0.0192 |
| network n2 | 0.0225 |
| network n3 | 0.0300 |

- **Strength by data:** n1 −239, n2 −52, n3 −31 Elo. More and better-matched data keeps helping, but less
  each time.
- **This check no longer predicts strength:** n3 plays better than n2, yet its loss on these positions is
  higher. It stays a diagnostic, not a gate; the SPRT decides.
- **Next:**
  - 256 hidden units on the same data. Training on CPU here takes about 2.5× longer, about 2 h; on a GPU it
    takes minutes.
  - Middlegames are the scarcest phase, so the next data should come from self-play played by the latest
    network.

### n4: 768 → 256×2 → 1 on the n3 data (v3) — rejected

- **Training:** 30 epochs on CPU, about 260 s per epoch. Validation loss 0.0116 and test loss 0.0116, against
  0.0122 for n3. The engine and trainer agree on all 358 check positions.
- **SPRT,** network vs hand-written evaluation (same binary): **H0 accepted.** 318 games, +99 =53 −166,
  Elo −74 ± 35, LLR −2.27. Pentanomial [45, 21, 60, 22, 11].
- **Speed (`bench`):** about 585k nodes/s with n4, against 877k with n3. The engine's hidden-layer code is
  plain C without explicit SIMD, so doubling the hidden layer costs about a third of the speed.
- **Reading:** the better fit does not pay for the lost speed. n3 (128 units) stays the best network, at
  −31 Elo.
- **Next:** make the network code faster (vectorised accumulator updates and output layer) before trying
  wider networks again.

## Puzzle test

`benchmarks/puzzles.py` plays puzzles from the Lichess puzzle database (CC0) offline. Lichess's rule
applies: every move must match the solution, except that any checkmate also solves the puzzle. It takes the
first 200 puzzles of each rating band from the file, at 100,000 nodes per move. With fixed nodes both
evaluations search the same amount, so this compares what each one sees, not its speed.

| Rating | Hand-written | Network n3 |
|---|---|---|
| under 1000 | 99.0% | 99.5% |
| 1000–1499 | 100.0% | 99.0% |
| 1500–1999 | 89.5% | 96.0% |
| 2000–2499 | 75.0% | 82.5% |
| 2500+ | 51.0% (44–58) | 65.0% (58–71) |
| all 1,000 | **82.9%** (80.4–85.1) | **88.4%** (86.3–90.2) |

The network finds more tactics per node, mostly in puzzles rated 1500 and above, yet it loses games
(−31 Elo). So n3's weakness is not tactics: it is elsewhere, for example quiet positions or speed per
second.

## Faster network code: n3 and n4 now beat the hand-written evaluation

- **Change:** each move updates the hidden layer in one pass instead of three to five, and the hidden-layer
  and output loops work in fixed blocks of 16 values, which GCC and Clang vectorise at `-O2`. Hidden sizes
  must now be a multiple of 16.
- **Same results:** `bench` node counts are identical before and after for the hand-written evaluation, n3
  and n4. The engine and trainer still agree on all 358 check positions.
- **Speed (`bench`, best of 3):** n3 about 890k → 1.31M nodes/s (+47%), n4 about 605k → 1.15M (+90%).
  The hand-written evaluation runs at about 700k.
- **SPRT,** network vs hand-written evaluation (same binary, 5+0.05): **H1 accepted for both.**

| Network | Games | W / D / L | Elo | Before the speed-up |
|---|---|---|---|---|
| n4 (256) | 828 | 420 / 98 / 310 | **+46 ± 23** | −74 ± 35 |
| n3 (128) | 952 | 474 / 113 / 365 | **+40 ± 21** | −31 ± 23 |

- **Reading:** speed, not knowledge, was what held the networks back. Both are now stronger than the
  hand-written evaluation. The two results overlap, so n4 vs n3 needs its own match before one is deployed.

## n3 becomes the built-in evaluation

- **n4 vs n3** (both with the faster network code, 5+0.05): no decision after 2,300 games, +861 =595 −844,
  Elo +2.6 ± 12.1, LLR −0.38. The match stopped at the 2-hour limit of the machine running it. Doubling the
  hidden layer buys nothing measurable.
- **Choice:** n3. Same strength as n4, about 15% faster, half the size.
- **Change:** `nnue_default.h` holds n3's weights (written by `training/nnue.py embed`) and the engine loads it
  at start, with no file to find. `UseNetwork false` gives the hand-written evaluation back; `EvalFile` still
  loads another network. `bench` node counts: built-in n3 815141, the same as n3 loaded from its file.

## n5: trained on more self-play and the bot's own games

- **Data:** 6,900 more self-play games with n3, 4M more Lichess evaluations and 16,119 positions from
  KestrelEngineBot's games, labelled by Stockfish. Dataset exported with up to 15M positions.
- **Training:** 128 hidden units, 30 epochs, resumed from n3. Validation loss 0.0122 at the end.
  The engine and trainer agree on all 358 check positions.
- **SPRT n5 vs n3** (5+0.05): **H1 accepted** after 398 games, +201 =95 −102, Elo **+88 ± 31**, LLR 2.89.

## Overnight search tests (multi-thread search, time use, move ordering, pruning)

All SPRT [0, 10], 5+0.05, both sides on network n5, Hash 16; each change against the engine before it.

| Change | Games | W / D / L | Elo | Result |
|---|---|---|---|---|
| `Threads 4` vs 1 (new multi-thread search, Lazy SMP) | 246 | 121 / 93 / 32 | **+132 ± 32** | H1 accepted |
| Hash table in quiescence search | 1,200 | 353 / 513 / 334 | +6 ± 14 | no decision, left out |
| History penalty for quiet moves that fail | 1,200 | 387 / 483 / 330 | +17 ± 14 | no decision alone |
| SEE pruning of losing moves near the leaves | 1,200 | 379 / 496 / 325 | +16 ± 15 | no decision alone |
| Countermove ordering | 1,200 | 346 / 532 / 322 | +7 ± 15 | no decision, left out |
| History penalty + SEE pruning together | 454 | 175 / 187 / 92 | **+64 ± 24** | H1 accepted |
| More time per move: 1/40 of the clock instead of 1/60 | 680 | 249 / 268 / 163 | **+44 ± 20** | H1 accepted |
| 1/28 of the clock vs 1/40 | 1,682 | 532 / 713 / 437 | **+20 ± 13** | H1 accepted |

- **Threads:** new UCI option `Threads` (default 1). Helper threads search the same position and share the
  hash table. Position and search tables are thread-local, so Windows and macOS builds, where that is slow,
  stay on one thread. `bench` (always one thread) is unchanged by the threads code: 815141 nodes.
- **Kept:** threads, history penalty, SEE pruning, 1/28 time use. `bench`: 756721 nodes.
- **All kept changes vs the engine before tonight,** both on one thread: 300 games, +143 =105 −52,
  **+109 ± 32**, H1 accepted. The 4-thread gain (+132 above) comes on top when the bot uses `Threads 4`.

## Pondering

- Kestrel now thinks on the opponent's time: `go ponder` searches without a clock, `ponderhit` starts the
  clock with the limits from that `go`, `stop` ends it. `bestmove` names the expected reply (`ponder ...`).
  Option `Ponder` is listed for GUIs. In lichess-bot set `ponder: true`.
- **Match:** pondering vs the same engine without it, 15+0.15, network n5, python-chess (the library
  lichess-bot uses; fastchess cannot ponder). Stopped by a machine restart after 158 of 400 games:
  +67 =70 −21, **+104 ± 41**. python-chess sends `stop` instead of `ponderhit`, so this measures only the warm
  hash table from pondering; real `ponderhit` keeps the search going and should do at least as well.

## n6–n8 and n10–n17: more self-play with the new search

Each round: 7,000 self-play games with the previous network and the new search (about 667,000 positions,
labelled by Stockfish), 4M more Lichess evaluations from the next unread part of the database, dataset
exported with up to 20M positions, 20 epochs resumed from the previous network. The engine and trainer agree on
all 358 check positions. SPRT [0, 10], 5+0.05, one thread.

| Network | Training positions | Validation loss | Games | W / D / L | Elo |
|---|---|---|---|---|---|
| n6 vs n5 | 13.1M | 0.01216 | 524 | 212 / 185 / 127 | **+57 ± 23**, H1 accepted |
| n7 vs n6 | 14.8M | 0.01152 | 710 | 235 / 322 / 153 | **+40 ± 19**, H1 accepted |
| n8 vs n7 | 16.5M | 0.01104 | 1,786 | 572 / 737 / 477 | **+18 ± 12**, H1 accepted |
| n10 vs n8 | 17.4M | 0.01092 | 914 | 310 / 383 / 221 | **+34 ± 17**, H1 accepted |
| n11 vs n10 | 18.0M | 0.01083 | 4,448 | 1,275 / 2,018 / 1,155 | **+9 ± 7**, H1 accepted |
| n12 vs n11 | 18.0M | 0.01082 | 4,656 | 1,291 / 2,195 / 1,170 | **+9 ± 7**, H1 accepted |
| n13 vs n12 | 18.0M | 0.01076 | 5,066 | 1,410 / 2,372 / 1,284 | **+9 ± 7**, H1 accepted |
| n14 vs n13 | 18.0M | 0.01078 | 3,188 | 878 / 1,536 / 774 | **+11 ± 8**, H1 accepted |
| n15 vs n14 | 18.0M | 0.01073 | 3,560 | 992 / 1,685 / 883 | **+11 ± 8**, H1 accepted |
| n16 vs n15 | 18.0M | 0.01067 | 3,948 | 992 / 1,949 / 1,007 | −1 ± 8, H0 accepted |
| n17 vs n15 | 18.0M | 0.01070 | 1,358 | 397 / 653 / 308 | **+23 ± 14**, H1 accepted |

n9 tried the larger network: 256 hidden units, widened from n8 so it started out equal to n8, trained on n8's
data. Its validation loss was lower (0.01043), but it was no stronger: +1.5 ± 7.7 Elo over 4,760 games, stopped
without a decision. It is about 15% slower per node, which cancels the better evaluation, so it was not kept.
n10 went back to 128 units with another round of self-play and Lichess data, and gained +34; n11, n12 and n13, one more round each, gained +9 each; n14 and n15 gained +11 each. n16 was no stronger than n15, so n17 was trained from n15 again with one more round of data, and gained +23.

Gains per round: +88, +57, +40, +18, +34, +9, +9, +9, +11, +11, +23. All networks are in `nnue/`; the built-in one is still n3.
