# A chess engine

Kestrel is a chess program you can play against. It also analyses your games and shows where they went
wrong. It runs offline on Windows, macOS and Linux.

![Kestrel reviewing the Opera Game](screenshot.png)

## Install

Download the file for your computer from the [latest release](https://github.com/mp635/chess_engine.c/releases/latest).
Everything Kestrel needs is included, so you don't have to install anything else.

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

To uninstall, use *Settings → Apps* on Windows, drag Kestrel to the Bin on macOS, run
`sudo pacman -R kestrel-chess` on Arch, or delete the AppImage. Your saved games are kept.
[packaging/README.md](packaging/README.md) lists where settings, games and logs are stored.

## What you can do

- **Play against Kestrel.** Pick a level from 400 to 2200, your colour and a clock (or no clock). The
  levels are rough estimates, not official ratings.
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

- **Evaluation**: who stands better, measured in pawns. +1.0 means White is about one pawn ahead. Negative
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

Since then, two engine changes have each beaten the version before them in a test match: +46 ± 20 and
+80 ± 25 Elo. Every test, including the ideas that failed, is in [docs/ENGINE_LOG.md](docs/ENGINE_LOG.md).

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

Extra commands: `d` shows the board, `legal` lists the legal moves, `book` lists the book moves, and
`go perft N` counts the positions N moves deep.

## Build from source (Arch Linux)

```bash
sudo pacman -S --needed base-devel git python tk python-pillow
pip install --user --break-system-packages chess
git clone https://github.com/mp635/chess_engine.c
cd chess_engine.c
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
  reductions, futility and late-move pruning, and aspiration windows.
- **Static exchange evaluation (SEE)** works out whether a capture loses material. Losing captures are
  searched last, and skipped at the end of the search.
- **Time management** uses a soft limit (don't start another iteration) and a hard limit (stop now). The
  soft limit shrinks when the best move stays the same and grows when it changes or the score drops.
- **Evaluation**: piece-square tables (PeSTO), plus mobility, king safety, pawn structure, the bishop pair
  and rooks on open files.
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
| `training/` | Experimental: learning from games and training a neural-network evaluation ([training/README.md](training/README.md)) |
| `assets/` | App icon |
| `packaging/` | Building the downloadable apps: PyInstaller spec, Windows installer, Arch PKGBUILD |
| `.github/workflows/` | Automatic builds and tests on Linux, Windows and macOS, and releases |
| `Makefile` | Build, test, install |

### Plans

- A neural-network evaluation. Work in progress: none of the networks trained so far beats the hand-written
  evaluation yet.
- Tune the hand-written evaluation on real games (Texel tuning).
- Endgame tablebases (Syzygy).
- Check the in-app levels against rated opponents. They are estimates today.
- Run on a Raspberry Pi inside a self-moving chessboard.

## Credits

- Opening data: [Lichess opening database](https://github.com/lichess-org/chess-openings) (CC0)
- Piece sets: cburnett (Colin M.L. Burnett, GPLv2+), merida (Armando Hernandez Marroquin, GPLv2+) and
  chessnut (Alexis Luengas, Apache 2.0), via lichess-org/lila. Licences are in each `pieces/*/LICENSE`.
- Evaluation tables: PeSTO by Ronald Friederich
- Full list, including bundled libraries: [CREDITS.txt](CREDITS.txt)

## Licence

GPL-3.0-or-later (see [LICENSE](LICENSE)). The packaged app includes python-chess, which is GPLv3, so the
packages must be shared under GPLv3-compatible terms.
