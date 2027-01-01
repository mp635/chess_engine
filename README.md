# A chess engine

Kestrel is a chess program you can play against, and it analyses your games. It runs offline on Windows, macOS and Linux.
It also plays online as [KestrelEngineBot](https://lichess.org/@/KestrelEngineBot) on Lichess.

![Kestrel reviewing the Opera Game](screenshot.png)

## Install

Download the file for your computer from the [latest release](https://github.com/mp635/chess_engine/releases/latest).

| Your computer | Download | Then |
|---|---|---|
| Windows 10 or 11 | `Kestrel-…-windows-x64-setup.exe` | Run it. Kestrel appears in the Start menu. |
| Mac with an Apple chip (M1 or newer) | `Kestrel-…-macos-arm64.dmg` | Open it and drag Kestrel into Applications. |
| Mac with an Intel chip | `Kestrel-…-macos-x86_64.dmg` | Open it and drag Kestrel into Applications. |
| Arch Linux | `kestrel-chess-…-x86_64.pkg.tar.zst` | Run `sudo pacman -U kestrel-chess-*.pkg.tar.zst`, then open Kestrel from your app menu. |
| Any other Linux | `Kestrel-…-x86_64.AppImage` | Make the file executable (in its properties, or `chmod +x`), then double-click it. It offers to add itself to your app menu. |

The app is not signed, so the first start may show a warning:

- **Windows** says "Windows protected your PC". Click *More info*, then *Run anyway*.
- **macOS** refuses to open it. Right-click Kestrel in Applications and choose *Open*.


## What you can do

- **Play against Kestrel.** Pick a level from 400 to 2200, your piece colour and a time control (or play without one). The
  levels are rough estimates.
- **Play a friend** on the same board.
- **Analyse a position.** Kestrel shows who is better and its best moves while you move the pieces. Click one
  of its suggested lines to play it.
- **Review a finished game.** Each move is marked as best, good, inaccuracy, mistake or blunder, and the
  turning points are listed with the move Kestrel would have played. [docs/REVIEW.md](docs/REVIEW.md)
  explains how the marks are decided.
- **Try other moves.** Play a different move at any point to start a side line. The original game stays.
  Right-click a move to promote or delete a line.
- **Set up any position** in the editor (*Editor*, or Ctrl+E) and analyse it.
- **Keep your games.** Every game is saved automatically and can be reopened from *Games*. You can also
  import and export games and positions.
- **Draw on the board.** Right-click and drag for an arrow, right-click a square for a circle.
- **Change the look.** Three boards and three piece sets in *Settings*.

The opening name is shown as you play, and the evaluation graph shows how the game went.
Click the graph to jump to that move.

Useful keys: ← and → step through the moves, F flips the board, R reviews the game, Space turns analysis on
or off, F1 opens the help.

### Words you will see

- **Evaluation**: who has a better position, measured in pawns. +1.0 means White is about one pawn ahead. Negative
  numbers mean Black is better.
- **Depth**: how many moves ahead the engine has looked. Higher usually means more reliable.
- **PGN** and **FEN**: standard text formats for a whole game (PGN) and for a single position (FEN). Most
  chess websites can import and export both.
- **Elo**: a rating number. If one player is rated 100 points higher, they score about 64% against the other.

## How strong is it?

Kestrel 1.1.0 played 200 games against Stockfish 19 at each of two fixed strength levels. Each game gave
8 seconds per side plus 0.08 seconds per move, and both sides played the same openings with each colour.

| Opponent | Kestrel's score | Elo difference (95% range) |
|---|---|---|
| Stockfish set to 2300 | 80.8% | +249 ± 62 |
| Stockfish set to 2700 | 41.0% | −63 ± 43 |

That places Kestrel 1.1.0 at about **2610 ± 35** on Stockfish's strength scale. It is a computer-vs-computer
number and can't be compared with a FIDE or Lichess rating.

Since then, every change has had to beat the version before it in a test match (Elo differences, 95% range):

| Change | Elo |
|---|---|
| Two search changes after 1.1.0 | +46 ± 20, +80 ± 25 |
| Neural-network evaluation (n3) vs the hand-written one | +40 ± 21 |
| Network n5 vs n3 | +88 ± 31 |
| Search: history penalty, SEE pruning, more time per move (all together) | +109 ± 32 |
| Multi-thread search: 4 threads vs 1 | +132 ± 32 |
| Pondering (thinking on the opponent's time) | about +104 ± 41 |
| Network n6 vs n5 | +57 ± 23 |
| Network n7 vs n6 | +40 ± 19 |
| Network n8 vs n7 | +18 ± 12 |
| Network n10 vs n8 | +34 ± 17 |
| Network n11 vs n10 | +9 ± 7 |
| Network n12 vs n11 | +9 ± 7 |
| Network n13 vs n12 | +9 ± 7 |
| Network n14 vs n13 | +11 ± 8 |
| Network n15 vs n14 | +11 ± 8 |
| Network n17 vs n15 | +23 ± 14 |

These are engine-vs-engine numbers at short time controls, not rating points on Lichess. Every test, including
the ideas that failed, is in [docs/ENGINE_LOG.md](docs/ENGINE_LOG.md).

## Use Kestrel in other chess apps

Kestrel speaks UCI, the standard language that chess programs use to talk to engines. You can add it to apps
such as En Croissant, Arena or Cute Chess. Build it with `make`, then point the app to the `kestrel` file.

You can also talk to it directly:

```bash
make
./kestrel
```

Then type, for example:

```
uci
setoption name MultiPV value 3
position startpos moves e2e4 e7e5
go movetime 2000
```

| Setting (UCI option) | What it does |
|---|---|
| `MultiPV` | How many best lines to show (1–10) |
| `UCI_LimitStrength`, `UCI_Elo` | Play at a chosen strength (400–2200) |
| `OwnBook`, `BookFile` | Use the opening book, or another Polyglot book file |
| `Hash` | Memory for remembered positions, in MB |
| `Threads` | CPU threads to search with (Linux; Windows and macOS builds use 1) |
| `Ponder` | Lets a GUI or lichess-bot have Kestrel think on the opponent's time (`go ponder`, `ponderhit`) |
| `UseNetwork` | Evaluate with the built-in neural network (default) or, when false, the hand-written evaluation |
| `EvalFile` | Use another network file instead of the built-in one, e.g. `nnue/n17.nnue` (the strongest) |

Extra commands: `d` shows the board, `legal` lists the legal moves, `book` lists the book moves, and
`go perft N` counts the positions N moves deep.

## Build from source (Arch Linux)

```bash
sudo pacman -S --needed base-devel git python tk python-pillow
pip install --user --break-system-packages chess
git clone https://github.com/mp635/chess_engine
cd chess_engine
make install
```

`python-chess` is not in Arch's official repositories, so it comes from pip (or the AUR: `yay -S python-chess`).
Then open Kestrel from your app menu, or run `kestrel-chess`. If that command is not found, add
`~/.local/bin` to your PATH.

- Update: `git pull && make install`
- Remove: `make uninstall`
- Build the downloadable packages yourself: `make dist` (see [packaging/README.md](packaging/README.md))

## For developers

### How the engine works

- **Move generation** is checked with perft: counting every position a few moves deep and comparing with
  known correct totals.
- **Search**: alpha-beta (PVS) with a transposition table, quiescence search, null-move pruning, late move
  reductions, futility and late-move pruning, aspiration windows, and history-based move ordering with a
  penalty for quiet moves that fail. On Linux it can search with several threads (Lazy SMP: the threads share
  one hash table), and it can think on the opponent's time (pondering).
- **Static exchange evaluation (SEE)** works out whether a capture loses material. Losing captures are
  searched last, and skipped at the end of the search.
- **Time management** uses a soft limit (don't start another iteration) and a hard limit (stop now). The
  soft limit shrinks when the best move stays the same and grows when it changes or the score drops.
- **Evaluation**: a small neural network (NNUE: 768 inputs, 128 hidden units per side, 1 output), trained on
  positions scored by Stockfish. The built-in network is n3; newer, stronger ones are in `nnue/` (load them
  with `EvalFile`). Each new network is trained further from the previous one on its self-play games plus more
  Lichess evaluations, and is kept only if it beats it. The older hand-written evaluation (PeSTO
  piece-square tables, mobility, king safety, pawn structure) is still there: set `UseNetwork` to false.
- **Opening book** built from the Lichess opening database, weighted toward sound, popular lines.

An engine change is kept only if it wins a statistical test match (SPRT) against the previous version, run
with [benchmarks/sprt.sh](benchmarks/sprt.sh).

### Tests

```bash
make test
```

This checks move generation (perft), finding a mate, and the opening book. `python gui.py --selftest` starts
the app, analyses, imports a game with a side line, reviews it, and fails on any error or on the window
freezing for more than 250 ms.

### Project layout

| Path | What it is |
|---|---|
| `engine.c` | The engine |
| `gui.py` | The desktop app |
| `book/` | Opening book: Lichess source data, build script, book file, tests |
| `pieces/` | Piece sets (SVG sources, PNGs, licences) and the script that renders them |
| `docs/` | How game review works; the engine change log with every test result |
| `benchmarks/` | Script for engine-vs-engine test matches |
| `nnue/` | Trained networks n3–n8, n10–n15 and n17, loadable with `EvalFile` |
| `training/` | Experimental: learning from games and training a neural-network evaluation ([training/README.md](training/README.md)) |
| `assets/` | App icon |
| `packaging/` | Building the downloadable apps: PyInstaller spec, Windows installer, Arch PKGBUILD |
| `.github/workflows/` | Automatic builds and tests on Linux, Windows and macOS, and releases |
| `Makefile` | Build, test, install |

## Credits

- Opening data: [Lichess opening database](https://github.com/lichess-org/chess-openings) (CC0)
- Piece sets: cburnett (Colin M.L. Burnett, GPLv2+), merida (Armando Hernandez Marroquin, GPLv2+) and
  chessnut (Alexis Luengas, Apache 2.0), via lichess-org/lila. Licences are in each `pieces/*/LICENSE`.
- Evaluation tables: PeSTO by Ronald Friederich
- Network training data: the [Lichess evaluation database](https://database.lichess.org/#evals) (CC0), and
  positions from Kestrel's own games scored by [Stockfish](https://stockfishchess.org) (GPLv3)
- Developed with help from [Claude Code](https://claude.com/claude-code), an AI coding assistant. Commits it
  helped with say so in a `Co-Authored-By` line.
- Full list, including bundled libraries: [CREDITS.txt](CREDITS.txt)

## Licence

GPL-3.0-or-later (see [LICENSE](LICENSE)). The packaged app includes python-chess, which is GPLv3, so the
packages must be shared under GPLv3-compatible terms.
