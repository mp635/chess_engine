#!/usr/bin/env python3
"""Kestrel learning data: collect the bot's Lichess games, analyse them offline with Stockfish, import
Stockfish-labelled positions from the Lichess evaluation database, and export versioned training datasets.

    learn.py collect [--user KestrelEngineBot] [--max N]
    learn.py analyse [--stockfish stockfish] [--nodes 500000] [--games N]
    learn.py import-evals FILE_OR_URL [--max N] [--min-depth 20] [--every K]
    learn.py export [--max N] [--seed 1] [--share-own 0.2]
    learn.py selfplay [--games 100] [--workers 2] [--nodes 5000] [--label-nodes 10000]
    learn.py export-own FILE.tsv.gz        the bot's Stockfish-labelled positions, to train on another machine
    learn.py import-own FILE.tsv.gz        and read them in there
    learn.py deployed VERSION [--net NAME]
    learn.py status

Stockfish is only a teacher here: it labels positions after the games. It never chooses Kestrel's moves.
Needs python-chess (already a GUI dependency). Data lives in $KESTREL_LEARN_DIR, default
~/.local/share/kestrel/learning. A Lichess token is optional (higher rate limit): read from $LICHESS_TOKEN,
never stored or printed.
"""
import argparse
import gzip
import hashlib
import json
import math
import os
import random
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request

import chess
import chess.engine
import chess.pgn

HERE = os.path.dirname(os.path.abspath(__file__))
DIR = os.environ.get("KESTREL_LEARN_DIR") or os.path.join(
    os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "kestrel", "learning")
BOT = "KestrelEngineBot"
API = "https://lichess.org/api/games/user/"
OVERLAP_MS = 24 * 3600 * 1000  # re-ask a day back: games still running at the last fetch are picked up later
BANDS = ((0.30, "blunder"), (0.20, "mistake"), (0.10, "inaccuracy"))  # same bands as the GUI (docs/REVIEW.md)
CP_CLIP = 2000  # exported labels: centipawns clipped, mate = +-CP_CLIP

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS deployments (at INTEGER, engine TEXT, net TEXT);
CREATE TABLE IF NOT EXISTS games (
    id TEXT PRIMARY KEY, created_at INTEGER, kestrel_color TEXT, kestrel_rating INTEGER, opp_name TEXT,
    opp_rating INTEGER, rated INTEGER, speed TEXT, time_control TEXT, eco TEXT, opening TEXT,
    result TEXT, status TEXT, engine TEXT, net TEXT, pgn TEXT, analysed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS moves (
    game_id TEXT, ply INTEGER, fen TEXT, uci TEXT, san TEXT, by_kestrel INTEGER,
    clock_cs INTEGER, think_cs INTEGER, lichess_cp INTEGER, lichess_mate INTEGER,
    PRIMARY KEY (game_id, ply));
CREATE TABLE IF NOT EXISTS analysis (
    game_id TEXT, ply INTEGER, phase TEXT, sf_cp INTEGER, sf_mate INTEGER, sf_best TEXT,
    kestrel_cp INTEGER, kestrel_best TEXT, loss REAL, tags TEXT, PRIMARY KEY (game_id, ply));
CREATE TABLE IF NOT EXISTS positions (
    epd TEXT PRIMARY KEY, cp INTEGER, mate INTEGER, best TEXT, depth INTEGER, nodes INTEGER,
    source TEXT, phase TEXT, added_at INTEGER, suspect INTEGER DEFAULT 0);
"""


def db():
    os.makedirs(DIR, exist_ok=True)
    con = sqlite3.connect(os.path.join(DIR, "learning.db"), timeout=120)  # wait out another learn.py writing
    con.executescript(SCHEMA)
    con.execute("PRAGMA journal_mode=WAL")  # a crash mid-write loses at most the last transaction
    return con


def expected(cp=None, mate=None):
    """Expected score 0..1 for the side the score belongs to."""
    if mate is not None:
        return 1.0 if mate > 0 else 0.0
    return 1 / (1 + math.exp(-0.00368208 * cp))


def phase(board):
    pieces = len(board.piece_map()) - len(board.pieces(chess.PAWN, 0)) - len(board.pieces(chess.PAWN, 1)) - 2
    if board.fullmove_number <= 10 and pieces >= 12:
        return "opening"
    return "endgame" if pieces <= 6 else "middlegame"


def add_position(con, board, cp, mate, best, depth, nodes, source):
    """Insert a side-to-move label. Same position from two sources: keep the deeper search, flag big disagreements."""
    epd = board.epd()
    old = con.execute("SELECT cp, mate, depth, nodes FROM positions WHERE epd=?", (epd,)).fetchone()
    if old:
        a = expected(old[0], old[1])
        b = expected(cp, mate)
        suspect = int(abs(a - b) > 0.25)
        deeper = (depth or 0, nodes or 0) > (old[2] or 0, old[3] or 0)
        if deeper:
            con.execute("UPDATE positions SET cp=?, mate=?, best=?, depth=?, nodes=?, source=?, suspect=? "
                        "WHERE epd=?", (cp, mate, best, depth, nodes, source, suspect, epd))
        elif suspect:
            con.execute("UPDATE positions SET suspect=1 WHERE epd=?", (epd,))
        return False
    con.execute("INSERT INTO positions VALUES (?,?,?,?,?,?,?,?,?,0)",
                (epd, cp, mate, best, depth, nodes, source, phase(board), int(time.time())))
    return True


# ------------------------------------------------------------------------------------------------ collect
def fetch(user, since, max_games):
    params = f"since={since}&finished=true&moves=true&pgnInJson=true&clocks=true&evals=true&opening=true&sort=dateAsc"
    if max_games:
        params += f"&max={max_games}"
    req = urllib.request.Request(f"{API}{user}?{params}",
                                 headers={"Accept": "application/x-ndjson", "User-Agent": "kestrel-learn"})
    token = os.environ.get("LICHESS_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                for line in r:
                    if line.strip():
                        yield json.loads(line)
            return
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 3:
                raise
            print("rate limited by Lichess: waiting a minute", file=sys.stderr)
            time.sleep(61)  # Lichess asks for a full minute after a 429


def store_game(con, g, user):
    """One game from the Lichess export API into games + moves. Returns False if skipped or already there."""
    if g.get("variant", "standard") not in ("standard", "fromPosition") or g.get("status") in ("aborted", "noStart"):
        return False
    if con.execute("SELECT 1 FROM games WHERE id=?", (g["id"],)).fetchone():
        return False
    players = g["players"]
    me = next((c for c in ("white", "black") if players[c].get("user", {}).get("id") == user.lower()), None)
    if me is None:
        return False
    opp = players["black" if me == "white" else "white"]
    winner = g.get("winner")
    result = "1/2-1/2" if not winner else ("1-0" if winner == "white" else "0-1")
    clock = g.get("clock") or {}
    tc = f"{clock['initial'] // 60}+{clock['increment']}" if clock else g.get("speed", "")
    op = g.get("opening") or {}
    dep = con.execute("SELECT engine, net FROM deployments WHERE at<=? ORDER BY at DESC LIMIT 1",
                      (g["createdAt"] // 1000,)).fetchone() or (None, None)
    con.execute("INSERT INTO games (id, created_at, kestrel_color, kestrel_rating, opp_name, opp_rating, rated, "
                "speed, time_control, eco, opening, result, status, engine, net, pgn) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (g["id"], g["createdAt"], me, players[me].get("rating"),
                 opp.get("user", {}).get("name") or f"AI level {opp.get('aiLevel')}", opp.get("rating"),
                 int(g.get("rated", False)), g.get("speed"), tc, op.get("eco"), op.get("name"), result,
                 g.get("status"), dep[0], dep[1], g.get("pgn")))
    board = chess.Board(g.get("initialFen") or chess.STARTING_FEN)
    clocks, evals = g.get("clocks") or [], g.get("analysis") or []
    inc_cs = clock.get("increment", 0) * 100
    last = {0: clock.get("initial", 0) * 100, 1: clock.get("initial", 0) * 100}  # by player parity
    for ply, san in enumerate((g.get("moves") or "").split()):
        move = board.parse_san(san)
        clk = clocks[ply] if ply < len(clocks) else None
        think = last[ply % 2] - clk + inc_cs if clk is not None and clock else None  # approximate: lag not known
        if clk is not None:
            last[ply % 2] = clk
        ev = evals[ply] if ply < len(evals) else {}
        mine = (board.turn == chess.WHITE) == (me == "white")
        con.execute("INSERT INTO moves VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (g["id"], ply, board.fen(), move.uci(), san, int(mine), clk, think, ev.get("eval"), ev.get("mate")))
        board.push(move)
    return True


def cmd_collect(a):
    con = db()
    row = con.execute("SELECT MAX(created_at) FROM games").fetchone()
    since = max(0, (row[0] or 0) - OVERLAP_MS)
    new = 0
    for g in fetch(a.user, since, a.max):
        new += store_game(con, g, a.user)
        con.commit()
    print(f"collected {new} new games")


# ------------------------------------------------------------------------------------------------ analyse
def score(info, turn):
    s = info["score"].pov(turn)
    return (None, s.mate()) if s.is_mate() else (s.score(), None)


def cmd_analyse(a):
    if hasattr(os, "nice"):
        os.nice(10)  # leave the CPU to live games first
    con = db()
    games = con.execute("SELECT id FROM games WHERE analysed=0 ORDER BY created_at LIMIT ?", (a.games,)).fetchall()
    if not games:
        print("nothing to analyse")
        return
    sf = chess.engine.SimpleEngine.popen_uci(a.stockfish)
    sf.configure({"Threads": a.threads, "Hash": 64})
    ke = chess.engine.SimpleEngine.popen_uci(a.kestrel)
    if "OwnBook" in ke.options:
        ke.configure({"OwnBook": False})
    try:
        for (gid,) in games:
            rows = con.execute("SELECT ply, fen, uci, by_kestrel, clock_cs, think_cs FROM moves WHERE game_id=? "
                               "ORDER BY ply", (gid,)).fetchall()
            status, color, result = con.execute("SELECT status, kestrel_color, result FROM games WHERE id=?",
                                                (gid,)).fetchone()
            lost = result == ("0-1" if color == "white" else "1-0")
            labels = []  # per position: (cp, mate, best) for the side to move
            for ply, fen, uci, mine, clk, think in rows:
                b = chess.Board(fen)
                info = sf.analyse(b, chess.engine.Limit(nodes=a.nodes))
                cp, mate = score(info, b.turn)
                best = info["pv"][0].uci() if info.get("pv") else None
                labels.append((cp, mate, best))
                add_position(con, b, cp, mate, best, info.get("depth"), a.nodes, "kestrel-games")
            final = chess.Board(rows[-1][1]) if rows else None
            if final:
                final.push_uci(rows[-1][2])
            for i, (ply, fen, uci, mine, clk, think) in enumerate(rows):
                if not mine:
                    continue
                b = chess.Board(fen)
                cp, mate, best = labels[i]
                before = expected(cp, mate)
                if i + 1 < len(labels):
                    after = 1 - expected(labels[i + 1][0], labels[i + 1][1])
                elif final.is_game_over(claim_draw=True):  # last move of the game
                    o = final.outcome(claim_draw=True)
                    after = 0.5 if o.winner is None else float(o.winner == b.turn)
                else:  # resignation, flag or agreed draw: the final position as Stockfish sees it
                    after = 1 - expected(*score(sf.analyse(final, chess.engine.Limit(nodes=a.nodes)), final.turn))
                loss = 0.0 if uci == best else max(0.0, before - after)
                tags = [name for limit, name in BANDS if loss >= limit][:1]
                move = chess.Move.from_uci(best) if best else None
                if loss >= 0.20 and move and (b.is_capture(move) or b.gives_check(move) or move.promotion):
                    tags.append("missed_tactic")  # heuristic: the better move was forcing
                if (mate is not None and mate > 0 or (cp or 0) >= 300) and after < expected(100):
                    tags.append("missed_win")
                if think is not None and clk is not None and think > 0.25 * (clk + think):
                    tags.append("long_think")
                if lost and status == "outoftime" and i == max(j for j, r in enumerate(rows) if r[3]):
                    tags.append("lost_on_time")
                kinfo = ke.analyse(b, chess.engine.Limit(depth=a.kestrel_depth))
                kcp, kmate = score(kinfo, b.turn)
                kbest = kinfo["pv"][0].uci() if kinfo.get("pv") else None
                if kmate is None and cp is not None:
                    err = max(-1000, min(1000, kcp)) - max(-1000, min(1000, cp))
                    if abs(err) >= 150:
                        tags.append("optimistic" if err > 0 else "pessimistic")
                con.execute("INSERT OR REPLACE INTO analysis VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (gid, ply, phase(b), cp, mate, best, kcp, kbest, round(loss, 4), ",".join(tags)))
            con.execute("UPDATE games SET analysed=1 WHERE id=?", (gid,))
            con.commit()
            print(f"analysed {gid}")
    finally:
        sf.quit()
        ke.quit()


# ------------------------------------------------------------------------------------------------ import-evals
def open_stream(src):
    """Lines of the Lichess evaluation database: a local .jsonl(.zst) file or a URL, streamed (the full file is
    tens of GB, so it is never stored)."""
    if src.startswith("http"):
        p = subprocess.Popen(["sh", "-c", 'curl -sfL "$1" | zstd -dc', "sh", src], stdout=subprocess.PIPE)
    elif src.endswith(".zst"):
        p = subprocess.Popen(["zstd", "-dc", src], stdout=subprocess.PIPE)
    else:
        return open(src, "rb"), None
    return p.stdout, p


def cmd_import_evals(a):
    con = db()
    f, proc = open_stream(a.source)
    seen = added = bad = 0
    try:
        for n, line in enumerate(f):
            if n % a.every:
                continue
            seen += 1
            try:
                d = json.loads(line)
                board = chess.Board(d["fen"] + " 0 1")
                ev = max(d["evals"], key=lambda e: e["depth"])
                pv = ev["pvs"][0]
                if ev["depth"] < a.min_depth or not board.is_valid():
                    bad += 1
                    continue
                sign = 1 if board.turn == chess.WHITE else -1  # the database scores from White's side
                cp, mate = pv.get("cp"), pv.get("mate")
                cp, mate = (cp * sign if cp is not None else None), (mate * sign if mate is not None else None)
                if cp is not None and abs(cp) > 15000:
                    bad += 1
                    continue
                best = pv.get("line", "").split(" ")[0] or None
                added += add_position(con, board, cp, mate, best, ev["depth"], ev.get("knodes", 0) * 1000,
                                      "lichess-evals")
            except (ValueError, KeyError, IndexError):
                bad += 1
            if seen % 10000 == 0:
                con.commit()
                print(f"read {seen}, added {added}, rejected {bad}", flush=True)
            if added >= a.max:
                break
    finally:
        con.commit()
        if proc:
            proc.kill()
    print(f"read {seen}, added {added}, rejected {bad}")


# ------------------------------------------------------------------------------------------------ export
def split_of(epd):
    """Fixed by the position itself, so a test position never becomes training data in a later version."""
    h = int(hashlib.sha1(epd.encode()).hexdigest()[:8], 16) % 100
    return "train" if h < 90 else "val" if h < 95 else "test"


def label(cp, mate):
    return (CP_CLIP if mate > 0 else -CP_CLIP) if mate is not None else max(-CP_CLIP, min(CP_CLIP, cp))


def quiet(epd, best):
    b = chess.Board(epd + " 0 1")
    return not b.is_check() and not (best and b.is_capture(chess.Move.from_uci(best)))


def cmd_export(a):
    """Sample the whole history (not just recent games), balanced over game phases, own games capped to a share."""
    con = db()
    rng = random.Random(a.seed)
    # Only row ids are held and shuffled; positions are read in batches (all rows at once no longer fit in memory).
    ids = [r[0] for r in con.execute("SELECT rowid FROM positions WHERE suspect=0")]
    rng.shuffle(ids)

    def rows_in_order():
        for i in range(0, len(ids), 20000):
            chunk = ids[i:i + 20000]
            got = {r[0]: r[1:] for r in con.execute(
                f"SELECT rowid, epd, cp, mate, best, source, phase FROM positions WHERE rowid IN ({','.join(map(str, chunk))})")}
            for rid in chunk:
                r = got[rid]
                if quiet(r[0], r[3]):
                    yield r

    rows = rows_in_order()
    own_cap = int(a.max * a.share_own)
    per_phase = a.max // 3
    taken, own, by_phase, out = 0, 0, {}, {"train": [], "val": [], "test": []}
    for epd, cp, mate, best, source, ph in rows:
        if taken >= a.max:
            break
        if by_phase.get(ph, 0) >= per_phase or (source == "kestrel-games" and own >= own_cap):
            continue
        by_phase[ph] = by_phase.get(ph, 0) + 1
        own += source == "kestrel-games"
        taken += 1
        out[split_of(epd)].append(f"{epd} | {label(cp, mate)}\n")
    root = os.path.join(DIR, "datasets")
    os.makedirs(root, exist_ok=True)
    version = 1 + max([int(d[1:]) for d in os.listdir(root) if d[1:].isdigit()] or [0])
    path = os.path.join(root, f"v{version}")
    os.makedirs(path)
    manifest = {"version": version, "created": int(time.time()), "seed": a.seed, "label": "cp, side to move",
                "clip": CP_CLIP, "phases": by_phase, "own_games_positions": own, "files": {}}
    for name, lines in out.items():
        with open(os.path.join(path, f"{name}.txt"), "w") as f:
            f.writelines(lines)
        with open(os.path.join(path, f"{name}.txt"), "rb") as f:
            manifest["files"][name] = {"positions": len(lines), "sha256": hashlib.sha256(f.read()).hexdigest()}
    with open(os.path.join(path, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=1)
    print(f"dataset v{version}: {taken} positions -> {path}")


# ------------------------------------------------------------------------------------------------ move own games
OWN_COLS = ("epd", "cp", "mate", "best", "depth", "nodes")


def cmd_export_own(a):
    """Positions from the bot's analysed games (source kestrel-games), one per line: tab-separated OWN_COLS."""
    rows = db().execute(f"SELECT {', '.join(OWN_COLS)} FROM positions WHERE source='kestrel-games'").fetchall()
    with gzip.open(a.file, "wt") as f:
        f.writelines("\t".join("" if v is None else str(v) for v in r) + "\n" for r in rows)
    print(f"{len(rows)} positions from Kestrel's games -> {a.file}")


def cmd_import_own(a):
    con = db()
    added = bad = 0
    num = lambda v: int(v) if v else None
    with gzip.open(a.file, "rt") as f:
        for line in f:
            try:
                epd, cp, mate, best, depth, nodes = line.rstrip("\n").split("\t")
                board = chess.Board(epd + " 0 1")
                if not board.is_valid() or (cp == "" and mate == ""):
                    raise ValueError
                added += add_position(con, board, num(cp), num(mate), best or None, num(depth), num(nodes),
                                      "kestrel-games")
            except ValueError:
                bad += 1
    con.commit()
    print(f"added {added} positions from Kestrel's games, rejected {bad}")


# ------------------------------------------------------------------------------------------------ selfplay
_W = {}


def _worker_init(a):
    if hasattr(os, "nice"):
        os.nice(10)
    _W["ke"] = chess.engine.SimpleEngine.popen_uci(a.kestrel)
    opts = {"OwnBook": False, "Hash": 16}
    if a.evalfile:
        opts["EvalFile"] = os.path.abspath(a.evalfile)
    _W["ke"].configure({k: v for k, v in opts.items() if k in _W["ke"].options})
    _W["sf"] = chess.engine.SimpleEngine.popen_uci(a.stockfish)
    _W["sf"].configure({"Threads": 1, "Hash": 16})
    _W["a"] = a


def _selfplay_game(seed):
    """One Kestrel-vs-Kestrel game from a random opening; every quiet position labelled by Stockfish."""
    a, ke, sf, rng = _W["a"], _W["ke"], _W["sf"], random.Random(seed)
    board = chess.Board()
    for _ in range(a.random_plies):  # exploration: a random opening, so games differ
        moves = list(board.legal_moves)
        if not moves:
            return []
        board.push(rng.choice(moves))
    out, lopsided = [], 0
    while not board.is_game_over(claim_draw=True) and board.ply() < 400:
        info = sf.analyse(board, chess.engine.Limit(nodes=a.label_nodes))
        cp, mate = score(info, board.turn)
        best = info["pv"][0].uci() if info.get("pv") else None
        if board.ply() == a.random_plies and (mate is not None or abs(cp) > 300):
            return []  # the random opening already decided the game: skip it
        out.append((board.fen(), cp, mate, best, info.get("depth")))
        lopsided = lopsided + 1 if mate is not None or abs(cp) > 1500 else 0
        if lopsided >= 6:  # adjudicated: one side is clearly winning
            break
        board.push(ke.play(board, chess.engine.Limit(nodes=a.nodes)).move)
    return out


def cmd_selfplay(a):
    """Positions from games Kestrel plays against itself, labelled by Stockfish (offline teacher only)."""
    import multiprocessing as mp
    con = db()
    added = games = 0
    seed0 = int(time.time())
    with mp.get_context("spawn").Pool(a.workers, _worker_init, (a,)) as pool:
        for positions in pool.imap_unordered(_selfplay_game, range(seed0, seed0 + a.games)):
            games += 1
            for fen, cp, mate, best, depth in positions:
                added += add_position(con, chess.Board(fen), cp, mate, best, depth, a.label_nodes, "selfplay")
            con.commit()
            if games % 20 == 0:
                print(f"{games} games, {added} new positions", flush=True)
    print(f"{games} games, {added} new positions")


# ------------------------------------------------------------------------------------------------ misc
def cmd_deployed(a):
    con = db()
    con.execute("INSERT INTO deployments VALUES (?,?,?)", (int(time.time()), a.version, a.net))
    con.commit()
    print(f"recorded: games from now on are tagged {a.version} / {a.net}")


def cmd_status(a):
    con = db()
    q = lambda s: con.execute(s).fetchall()
    print(f"data: {DIR}")
    print("games: {} ({} analysed)".format(*q("SELECT COUNT(*), COALESCE(SUM(analysed), 0) FROM games")[0]))
    for src, n in q("SELECT source, COUNT(*) FROM positions GROUP BY source"):
        print(f"positions from {src}: {n}")
    print("suspect labels:", q("SELECT COUNT(*) FROM positions WHERE suspect=1")[0][0])
    print("Kestrel's moves by tag:")
    counts = {}
    for (tags,) in q("SELECT tags FROM analysis WHERE tags!=''"):
        for t in tags.split(","):
            counts[t] = counts.get(t, 0) + 1
    for t, n in sorted(counts.items(), key=lambda x: -x[1]):
        print(f"  {t}: {n}")
    for ph, n, loss in q("SELECT phase, COUNT(*), AVG(loss) FROM analysis GROUP BY phase"):
        print(f"  {ph}: {n} moves, mean expected-score loss {loss:.3f}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--user", default=BOT)
    c.add_argument("--max", type=int, default=0)
    c = sub.add_parser("analyse")
    c.add_argument("--stockfish", default="stockfish")
    c.add_argument("--kestrel", default=os.path.join(HERE, "..", "kestrel"))
    c.add_argument("--nodes", type=int, default=500000)
    c.add_argument("--kestrel-depth", type=int, default=8)
    c.add_argument("--threads", type=int, default=1)
    c.add_argument("--games", type=int, default=50)
    c = sub.add_parser("import-evals")
    c.add_argument("source")
    c.add_argument("--max", type=int, default=100000)
    c.add_argument("--min-depth", type=int, default=20)
    c.add_argument("--every", type=int, default=1, help="take every k-th line, to spread over the file")
    c = sub.add_parser("export")
    c.add_argument("--max", type=int, default=1000000)
    c.add_argument("--seed", type=int, default=1)
    c.add_argument("--share-own", type=float, default=0.2, help="most of the dataset from Kestrel's own games")
    c = sub.add_parser("deployed")
    c.add_argument("version")
    c.add_argument("--net", default="classical")
    c = sub.add_parser("selfplay")
    c.add_argument("--games", type=int, default=100)
    c.add_argument("--workers", type=int, default=2, help="parallel games; each uses one CPU thread")
    c.add_argument("--nodes", type=int, default=5000, help="Kestrel's search per move")
    c.add_argument("--label-nodes", type=int, default=10000, help="Stockfish's search per position label")
    c.add_argument("--random-plies", type=int, default=8)
    c.add_argument("--evalfile", help="let Kestrel play with this network (later generations)")
    c.add_argument("--stockfish", default="stockfish")
    c.add_argument("--kestrel", default=os.path.join(HERE, "..", "kestrel"))
    sub.add_parser("export-own").add_argument("file")
    sub.add_parser("import-own").add_argument("file")
    sub.add_parser("status")
    a = p.parse_args(argv)
    {"collect": cmd_collect, "analyse": cmd_analyse, "import-evals": cmd_import_evals, "export": cmd_export,
     "deployed": cmd_deployed, "selfplay": cmd_selfplay, "status": cmd_status, "export-own": cmd_export_own,
     "import-own": cmd_import_own}[a.cmd](a)


if __name__ == "__main__":
    main()
