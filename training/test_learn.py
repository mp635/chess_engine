#!/usr/bin/env python3
"""Offline tests for learn.py: no network. The analysis test runs only when Stockfish and ./kestrel exist.
    python3 training/test_learn.py [path/to/stockfish]"""
import json
import os
import shutil
import sys
import tempfile

TMP = tempfile.mkdtemp()
os.environ["KESTREL_LEARN_DIR"] = TMP
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import learn  # noqa: E402

# Two games in the shape of the Lichess export API (application/x-ndjson, pgnInJson, clocks, opening, evals)
# and one aborted game that must be skipped.
SCHOLAR = {"id": "g1", "rated": True, "variant": "standard", "speed": "blitz", "createdAt": 1765000000000,
           "status": "mate", "winner": "white",
           "players": {"white": {"user": {"name": "KestrelEngineBot", "id": "kestrelenginebot"}, "rating": 2100},
                       "black": {"user": {"name": "someone", "id": "someone"}, "rating": 1900}},
           "opening": {"eco": "C20", "name": "King's Pawn Game"},
           "moves": "e4 e5 Bc4 Nc6 Qh5 Nf6 Qxf7#", "clocks": [18003, 18003, 17800, 17500, 17000, 17100, 16900],
           "clock": {"initial": 180, "increment": 2}, "pgn": "1. e4 e5 2. Bc4 Nc6 3. Qh5 Nf6 4. Qxf7# 1-0"}
RESIGN = {"id": "g2", "rated": False, "variant": "standard", "speed": "rapid", "createdAt": 1765000100000,
          "status": "resign", "winner": "white",
          "players": {"white": {"user": {"name": "other", "id": "other"}, "rating": 2000},
                      "black": {"user": {"name": "KestrelEngineBot", "id": "kestrelenginebot"}, "rating": 2110}},
          "moves": "d4 d5 c4 e6 Nc3 Bb4 Qa4+ Qd7", "clock": {"initial": 600, "increment": 0}}
ABORTED = dict(SCHOLAR, id="g3", status="aborted")

con = learn.db()
assert learn.store_game(con, SCHOLAR, "KestrelEngineBot")
assert not learn.store_game(con, SCHOLAR, "KestrelEngineBot"), "duplicate import"
assert learn.store_game(con, RESIGN, "KestrelEngineBot")
assert not learn.store_game(con, ABORTED, "KestrelEngineBot"), "aborted games are skipped"
con.commit()
g = con.execute("SELECT kestrel_color, kestrel_rating, opp_rating, time_control, eco, result FROM games WHERE id='g1'").fetchone()
assert g == ("white", 2100, 1900, "3+2", "C20", "1-0"), g
mine = con.execute("SELECT COUNT(*) FROM moves WHERE game_id='g2' AND by_kestrel=1").fetchone()[0]
assert mine == 4, mine
think = con.execute("SELECT think_cs FROM moves WHERE game_id='g1' AND ply=2").fetchone()[0]
assert think == 18003 - 17800 + 200, think  # clock before - clock after + increment
print("ok   collect: games stored once, aborted skipped, colours, clocks")

# deployments tag later games with the version live at the time
con.execute("INSERT INTO deployments VALUES (?,?,?)", (1765000050, "1.2.0", "classical"))
con.commit()
assert learn.store_game(con, dict(RESIGN, id="g4"), "KestrelEngineBot")
assert con.execute("SELECT engine FROM games WHERE id='g4'").fetchone()[0] == "1.2.0"
assert con.execute("SELECT engine FROM games WHERE id='g1'").fetchone()[0] is None
con.execute("DELETE FROM games WHERE id='g4'")
con.execute("DELETE FROM moves WHERE game_id='g4'")
con.commit()
print("ok   deployments: version recorded per game")

# Lichess evaluation database lines: scores from White's side, converted to the side to move
ev = os.path.join(TMP, "evals.jsonl")
with open(ev, "w") as f:
    f.write(json.dumps({"fen": "7r/1p3k2/p1bPR3/5p2/2B2P1p/8/PP4P1/3K4 b - -", "evals": [
        {"pvs": [{"cp": 69, "line": "f7g7 e6e2"}], "knodes": 4189972, "depth": 46}]}) + "\n")
    f.write(json.dumps({"fen": "6k1/6p1/8/4K3/4NN2/8/8/8 w - -", "evals": [
        {"pvs": [{"mate": 15, "line": "e5e6"}], "knodes": 1, "depth": 95}]}) + "\n")
    f.write(json.dumps({"fen": "8/8/8/8/8/8/8/8 w - -", "evals": [{"pvs": [{"cp": 0}], "depth": 30}]}) + "\n")
    f.write(json.dumps({"fen": "8/4r3/2R2pk1/6pp/3P4/6P1/5K1P/8 b - -", "evals": [
        {"pvs": [{"cp": 0, "line": "e7a7"}], "depth": 12}]}) + "\n")
    f.write("{broken\n")
learn.main(["import-evals", ev])
rows = dict(con.execute("SELECT epd, cp FROM positions").fetchall())
assert rows["7r/1p3k2/p1bPR3/5p2/2B2P1p/8/PP4P1/3K4 b - -"] == -69, "Black to move: White's +69 is -69"
assert con.execute("SELECT mate FROM positions WHERE epd LIKE '6k1/6p1%'").fetchone()[0] == 15
assert len(rows) == 2, "empty board, shallow (depth 12) and broken lines rejected"
print("ok   import-evals: side-to-move sign, mate, invalid and shallow lines rejected")

# conflicting labels for one position are flagged
b = learn.chess.Board("7r/1p3k2/p1bPR3/5p2/2B2P1p/8/PP4P1/3K4 b - - 0 1")
learn.add_position(con, b, 600, None, None, 10, 1000, "test")
assert con.execute("SELECT suspect, cp FROM positions WHERE epd=?", (b.epd(),)).fetchone() == (1, -69)
con.execute("UPDATE positions SET suspect=0")
con.commit()
print("ok   conflicting labels: deeper label kept, position flagged")

sf = sys.argv[1] if len(sys.argv) > 1 else shutil.which("stockfish")
ke = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "kestrel")
if sf and os.path.exists(ke):
    learn.main(["analyse", "--stockfish", sf, "--nodes", "20000", "--kestrel-depth", "4"])
    tags = dict(((r[0], r[1]), r[2]) for r in con.execute("SELECT game_id, ply, tags FROM analysis"))
    loss = dict(((r[0], r[1]), r[2]) for r in con.execute("SELECT game_id, ply, loss FROM analysis"))
    assert set(k[0] for k in tags) == {"g1", "g2"} and all(k[1] % 2 == (k[0] == "g2") for k in tags), tags
    assert loss[("g1", 6)] == 0.0, "Qxf7# is the best move"
    assert "blunder" in tags[("g2", 7)] or "mistake" in tags[("g2", 7)], tags  # 4... Qd7?? loses the bishop
    assert con.execute("SELECT COUNT(*) FROM games WHERE analysed=1").fetchone()[0] == 2
    print("ok   analyse: Kestrel's moves only, best move = no loss, the queen-pin blunder found")
    # its own process: self-play workers re-import the main script, which must not be this test
    import subprocess
    subprocess.run([sys.executable, learn.__file__, "selfplay", "--games", "2", "--workers", "1", "--nodes", "500",
                    "--label-nodes", "2000", "--stockfish", sf], check=True)
    n = con.execute("SELECT COUNT(*) FROM positions WHERE source='selfplay'").fetchone()[0]
    assert n > 10, n
    print(f"ok   selfplay: {n} Stockfish-labelled positions from Kestrel's own games")
else:
    print("skip analyse: no stockfish or ./kestrel")

learn.main(["export", "--max", "100", "--share-own", "0.5"])
m = json.load(open(os.path.join(TMP, "datasets", "v1", "manifest.json")))
total = sum(f["positions"] for f in m["files"].values())
assert total > 0 and m["version"] == 1, m
for name in ("train", "val", "test"):
    for line in open(os.path.join(TMP, "datasets", "v1", f"{name}.txt")):
        epd, cp = line.rsplit(" | ", 1)
        assert learn.split_of(epd) == name and abs(int(cp)) <= learn.CP_CLIP
learn.main(["export", "--max", "100"])
assert os.path.exists(os.path.join(TMP, "datasets", "v2", "manifest.json"))
print("ok   export: versioned, splits fixed by position, labels clipped")
# own games move between machines: export, import into an empty database, same rows
b = learn.chess.Board("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1")
learn.add_position(con, b, None, 1, "a1a8", 20, 500000, "kestrel-games")
con.commit()
own = os.path.join(TMP, "own.tsv.gz")
learn.main(["export-own", own])
rows = lambda c: c.execute("SELECT epd, cp, mate, best, depth, nodes FROM positions WHERE source='kestrel-games' "
                           "ORDER BY epd").fetchall()
before = rows(con)
os.environ["KESTREL_LEARN_DIR"] = learn.DIR = os.path.join(TMP, "other")
learn.main(["import-own", own])
assert rows(learn.db()) == before and len(before) > 0, (rows(learn.db()), before)
learn.DIR = TMP
print("ok   export-own / import-own: the bot's positions move between machines unchanged")
learn.main(["status"])
shutil.rmtree(TMP)
print("all passed")
