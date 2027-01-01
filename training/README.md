# Kestrel learning pipeline

Tools that turn Kestrel's games into training data. Stockfish is used only offline, as a teacher that labels
positions after the games. It never chooses Kestrel's moves.

## Status

| Stage | State |
|---|---|
| 1. Audit | Done (below) |
| 2. Collect the bot's Lichess games | Implemented. Tested offline against API-shaped fixtures; not yet run against lichess.org |
| 3. Offline mistake analysis (Stockfish + Kestrel's own eval) | Implemented and tested |
| 4. Dataset: Lichess eval DB import, dedup, validation, versioned splits | Implemented and tested (live stream of the Lichess eval DB: 20,000 positions in 4 s) |
| 5. NNUE: C inference + PyTorch trainer | Implemented and tested: engine and trainer agree exactly. Four networks tried. With the faster network code, n3 (+40 Elo) and n4 (+46 Elo) beat the hand-written evaluation; n5 beats n3 by +88 ± 31, n6 beats n5 by +57 ± 23, n7 beats n6 by +40 ± 19, n8 beats n7 by +18 ± 12, n10 beats n8 by +34 ± 17, n11 beats n10 by +9 ± 7, n12 beats n11 by +9 ± 7, n13 beats n12 by +9 ± 7, n14 beats n13 by +11 ± 8, n15 beats n14 by +11 ± 8, n17 beats n15 by +23 ± 14 (n9, a 256-unit network, was no stronger) |
| 6. Candidate vs deployed network (fastchess SPRT) | Planned. `benchmarks/sprt.sh` already does the match part |
| 7. Safe deployment between games, rollback | Planned |
| 8. Self-play data (Kestrel vs Kestrel, positions labelled by Stockfish) | Implemented and tested; 21,000 games so far (2.03M positions) |
| 9. Adaptive opening book | Planned |
| 10. Dashboard, 11. Obsidian export, 12. RL experiments | Planned, in that order |

### Audit (December 2026)

- The engine evaluation was hand-written: tapered material and piece-square tables, pawn structure, bishop
  pair, king-zone attacks. There was **no neural
  network** and no training code.
- The repository has no Lichess bot code. The bot runs from lichess-bot on the owner's machine, with its own
  config and token. These tools do not read that token. The game export API works without one.
- Existing learning-related pieces: the opening book build (`book/`), the game review in the GUI (same
  expected-score bands as stage 3 here), `benchmarks/sprt.sh` (fastchess SPRT).

## Data

Everything goes in one SQLite file, `$KESTREL_LEARN_DIR/learning.db`. The default directory is
`~/.local/share/kestrel/learning`. Datasets are written to `datasets/vN/` in the same directory.

| Table | Holds |
|---|---|
| `games` | One row per game: Lichess id, PGN, both ratings, time control, ECO and opening, result, end status, engine and network version |
| `moves` | Every ply: the position before it, the move, the clock, approximate thinking time (from clock differences), and Lichess's eval if the game was analysed there |
| `analysis` | Each Kestrel move: Stockfish's score and best move, Kestrel's own score and best move at a fixed depth, expected-score loss, tags |
| `positions` | Training labels: one row per position (deduplicated), centipawns for the side to move, depth or nodes, source, phase, and a suspect flag |
| `deployments` | When each engine and network version went live. Games are tagged with the version live when they started |

Kestrel's search depth for its Lichess moves is not stored: the Lichess API does not carry it.

## Use

```bash
python3 training/learn.py collect                  # new finished games of KestrelEngineBot
python3 training/learn.py analyse --games 20       # needs stockfish in PATH (pacman -S stockfish) and ./kestrel
python3 training/learn.py import-evals https://database.lichess.org/lichess_db_eval.jsonl.zst --max 2000000 --every 20
python3 training/learn.py selfplay --games 2000 --workers 4   # Kestrel vs Kestrel, ~100 labelled positions a game
python3 training/learn.py export --max 1000000     # -> datasets/vN/{train,val,test}.txt + manifest.json
python3 training/learn.py deployed 1.2.0 --net classical   # after putting a new version on the bot
python3 training/learn.py status
python3 training/test_learn.py                     # offline tests
```

- **collect** asks Lichess for the bot's finished games since a day before the newest stored game. Games
  already stored are skipped. It makes one request at a time and waits a full minute after a 429, as Lichess
  asks. `LICHESS_TOKEN` in the environment is optional.
- **analyse** runs at lower CPU priority (`nice` 10). Stockfish uses `--nodes` per position (default 500k) and
  `--threads` (default 1). Each Kestrel move is tagged:
  - **Move quality** — `blunder`, `mistake`, `inaccuracy`: expected-score loss ≥ 0.30, ≥ 0.20, ≥ 0.10.
  - **Missed chances** — `missed_tactic`: a loss ≥ 0.20 where Stockfish's move was a capture, check or
    promotion (a heuristic). `missed_win`: Kestrel was +3 or had a mate, and it is gone after the move.
  - **Evaluation error** — `optimistic` or `pessimistic`: Kestrel's own score is 150 cp or more off
    Stockfish's.
  - **Time** — `long_think`: more than a quarter of the clock spent on one move. `lost_on_time` marks
    Kestrel's last move in a game lost on time.
  - **Phase** — opening, middlegame or endgame, from move number and pieces left.
- **import-evals** streams the Lichess evaluation database: tens of GB, never stored whole.
  - It takes every k-th line and keeps the deepest evaluation of each position.
  - Scores are converted from White's side to the side to move.
  - It rejects illegal positions, depth below 20 and absurd scores.
- **export** samples from the whole history, not just recent games, so older positions stay in the data:
  - balanced over phases;
  - Kestrel's own games capped at 20% by default;
  - only quiet positions (not in check, best move not a capture);
  - positions flagged suspect left out.

  Train, validation and test are split by a hash of the position, so a test position never becomes training
  data in a later version. Each version records its seed, counts and file checksums.
- **selfplay**: Kestrel plays itself at `--nodes` per move (default 5000), with up to `--workers`
  games running at once.
  - Each game starts with `--random-plies` random moves (default 8), and is skipped if Stockfish already sees
    one side 3 pawns up.
  - Games are adjudicated once one side is 15 pawns up or mates for 6 plies in a row.
  - Stockfish labels every position at `--label-nodes` (default 10,000). It never picks Kestrel's moves.
  - It runs at low priority. About 130 positions a second with 4 workers on a 4-core machine.
  - `--evalfile` lets Kestrel play with a network, so later networks learn from the positions their
    predecessor reaches.
- When two sources label the same position, the deeper search wins. If they differ by more than 0.25 in
  expected score, the position is marked `suspect` and left out of exports.

## Neural network (NNUE)

The engine plays with the network in `nnue_default.h` (n3), which is compiled in. The UCI option `EvalFile`
loads another network file, and `UseNetwork` false switches to the hand-written evaluation. To make a new
network the default: `python3 training/nnue.py embed RUN_DIR/kestrel.nnue`, then `make`.

Network layout:
- **Inputs:** 768, which is 12 piece kinds × 64 squares, seen from each side.
- **Hidden layer:** `--hidden` units, default 128, shared by both sides and updated incrementally with every move.
- **Activation:** clipped ReLU.
- **Output:** one score, read as centipawns for the side to move.

The weights are integers (int16 hidden layer, scales 255 and 64), so play needs only the CPU.

```bash
pip install torch numpy                       # training only; play does not need it
python3 training/nnue.py train ~/.local/share/kestrel/learning/datasets/v1 --hidden 128
python3 training/nnue.py check RUN_DIR ~/.local/share/kestrel/learning/datasets/v1   # engine == trainer
NEW_OPTS=option.EvalFile=$PWD/RUN_DIR/kestrel.nnue benchmarks/sprt.sh ./kestrel ./kestrel   # vs the built-in network
OLD_OPTS=option.UseNetwork=false benchmarks/sprt.sh ./kestrel ./kestrel   # built-in network vs hand-written
```

- **What train does:**
  - Loss: mean squared error on expected score, sigmoid(output) against sigmoid(label/400).
  - Optimiser: Adam. The learning rate drops when the validation loss stalls, and training stops after
    `--patience` epochs without improvement.
  - It writes `last.pt` every epoch by writing a temporary file and renaming it, so a crash never leaves a
    half-written checkpoint. It also keeps `best.pt`, plus `train.json` with the full history and the test loss.
- **Run options:** `--resume` continues an interrupted run. `--init old/best.pt` retrains from an earlier
  network instead of starting from scratch. `--seed` makes runs repeatable on the CPU; GPU runs can differ
  slightly.
- **GPU:** CUDA is used when available. The whole dataset is kept on the GPU: about 0.6 GB per million positions.
- **check** compares the engine's `eval` command with the same integer arithmetic in Python. It covers 300
  dataset positions and three played games with captures, castling, en passant, promotion and underpromotion.

### First experiment: rejected (December 2026, CPU only)

- **Data:** 2.15M Lichess eval-database positions. Network: 128 hidden units.
- **Fit:** after 30 epochs, test loss 0.0140. The hand-written evaluation scores 0.0235.
- **Match:** it still lost **−239 ± 68 Elo** against the hand-written evaluation.
- **Why:** on positions from Kestrel's own games, the network's loss is 0.0475 against 0.0167 for the
  hand-written evaluation. The database positions are not the kind a search meets.
- **Next:** that is why `selfplay` exists. Details are in `docs/ENGINE_LOG.md`.

### Second experiment: rejected, but much closer

- **Data:** 3.13M positions: the eval database plus 15,000 self-play games.
- **Fit:** test loss 0.0120.
- **Match:** **−52 ± 30 Elo** against the hand-written evaluation (n1 was −239).
- **On positions from its own games:** loss 0.0260, against 0.0157 for the hand-written evaluation. The
  network still lags there.
- **Next:** more data, and self-play with the network playing. Details are in `docs/ENGINE_LOG.md`.

### Third experiment: rejected, closer again

- **Data:** 7.9M positions: the eval database plus self-play, partly played by n2.
- **Fit:** test loss 0.0122.
- **Match:** **−31 ± 23 Elo** against the hand-written evaluation.
- **Trend:** −239, then −52, then −31 Elo. Next: a larger network (256 hidden units). Details are in
  `docs/ENGINE_LOG.md`.

### Fourth experiment: a wider network, rejected

- **Network:** 256 hidden units on the same 7.9M positions.
- **Fit:** test loss 0.0116, better than n3's 0.0122.
- **Match:** **−74 ± 35 Elo**. The engine runs about a third slower with it, and the better fit does not
  make up for that.
- **Next:** speed up the network code before trying wider networks again.

## Known limits

- The Lichess API call has only been tested offline against fixtures shaped like its documented output. Run
  `collect` once and check `status`.
- Thinking time is estimated from clock differences, so network lag counts as thinking.
- Games played before `deployed` was first run have no engine version.
- `export` reads every position into memory, which is fine up to a few million.
