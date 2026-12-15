#!/usr/bin/env python3
"""Train Kestrel's evaluation network (NNUE) on a dataset exported by learn.py, and export it for the engine.

    nnue.py train DATASET_DIR [--hidden 128] [--epochs 30] [--lr 1e-3] [--batch 16384] [--init NET.pt] [--resume]
    nnue.py export RUN_DIR             -> RUN_DIR/kestrel.nnue (integer weights the engine loads with EvalFile)
    nnue.py check RUN_DIR --engine ./kestrel   integer inference here must match the engine's "eval" exactly
    nnue.py embed NET.nnue             -> nnue_default.h, the network built into the engine (then rebuild it)

Network: 768 inputs (own/their piece type x square, seen from the side to move and from the other side), a hidden
layer of --hidden units per side shared by both sides, clipped ReLU, one output. Output x 400 = centipawns.
Loss: mean squared error between sigmoid(output) and sigmoid(label / 400), i.e. on expected score.
Needs PyTorch (CUDA used when available) and numpy. Not needed to play: the engine reads only kestrel.nnue.
"""
import argparse
import json
import os
import random
import struct
import subprocess
import sys
import time

import numpy as np

QA, QB, SCALE, PAD = 255, 64, 400, 768
CLIP = 127 / 64  # keeps every hidden sum inside int16 after quantisation (32 pieces x 1.98 x 255 < 32767)
PIECES = "PNBRQKpnbrqk"


def features(epd):
    """Feature indices from the side to move's view and from the other side's view (same layout as engine.c)."""
    placement, turn = epd.split()[:2]
    stm = 0 if turn == "w" else 1
    out = ([], [])
    rank, file = 7, 0
    for ch in placement:
        if ch == "/":
            rank, file = rank - 1, 0
        elif ch.isdigit():
            file += int(ch)
        else:
            k = PIECES.index(ch)
            color, ptype, sq = k // 6, k % 6, rank * 8 + file
            for i, persp in enumerate((stm, 1 - stm)):
                s = sq ^ 56 if persp == 1 else sq
                out[i].append(((0 if color == persp else 6) + ptype) * 64 + s)
            file += 1
    return out


def load_split(path):
    """dataset text file -> (stm features [N,32], other features [N,32], labels [N]) cached as .npz"""
    cache = path[:-4] + ".npz"
    if os.path.exists(cache) and os.path.getmtime(cache) >= os.path.getmtime(path):
        d = np.load(cache)
        return d["a"], d["b"], d["y"]
    lines = open(path).read().splitlines()
    a = np.full((len(lines), 32), PAD, np.int16)
    b = np.full((len(lines), 32), PAD, np.int16)
    y = np.empty(len(lines), np.float32)
    for n, line in enumerate(lines):
        epd, cp = line.rsplit(" | ", 1)
        fa, fb = features(epd)
        a[n, :len(fa)], b[n, :len(fb)], y[n] = fa, fb, float(cp)
    np.savez(cache, a=a, b=b, y=y)
    return a, b, y


def model(hidden):
    import torch
    import torch.nn as nn

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.ft = nn.Embedding(769, hidden, padding_idx=PAD)  # row 768 is the "no piece" padding, always 0
            nn.init.normal_(self.ft.weight, std=0.05)
            with torch.no_grad():
                self.ft.weight[PAD] = 0
            self.ftb = nn.Parameter(torch.zeros(hidden))
            self.out = nn.Linear(2 * hidden, 1)

        def forward(self, a, b):
            x = torch.cat([self.ft(a).sum(1) + self.ftb, self.ft(b).sum(1) + self.ftb], 1).clamp(0, 1)
            return self.out(x).squeeze(1)

        def clip(self):
            with torch.no_grad():
                for p in (self.ft.weight, self.ftb, self.out.weight):
                    p.clamp_(-CLIP, CLIP)
    return Net()


def cmd_train(a):
    import torch
    random.seed(a.seed)
    np.random.seed(a.seed)
    torch.manual_seed(a.seed)
    dev = "cuda" if torch.cuda.is_available() and not a.cpu else "cpu"
    if a.threads:
        torch.set_num_threads(a.threads)
    data = {}
    for split in ("train", "val", "test"):
        fa, fb, y = load_split(os.path.join(a.dataset, f"{split}.txt"))
        data[split] = (torch.from_numpy(fa.astype(np.int64)).to(dev), torch.from_numpy(fb.astype(np.int64)).to(dev),
                       torch.sigmoid(torch.from_numpy(y).to(dev) / SCALE))
    manifest = json.load(open(os.path.join(a.dataset, "manifest.json")))
    run = a.out or os.path.join(os.path.dirname(os.path.abspath(a.dataset)), "..", "nets",
                                time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(run, exist_ok=True)
    net = model(a.hidden).to(dev)
    opt = torch.optim.Adam(net.parameters(), lr=a.lr, weight_decay=a.weight_decay)
    sched = torch.optim.lr_scheduler.ReduceLROnPlateau(opt, factor=0.3, patience=1)
    state = {"epoch": 0, "best": float("inf"), "bad": 0, "history": []}
    ck = os.path.join(run, "last.pt")
    if a.resume and os.path.exists(ck):  # continue an interrupted run exactly where it stopped
        c = torch.load(ck, map_location=dev)
        net.load_state_dict(c["net"]); opt.load_state_dict(c["opt"]); sched.load_state_dict(c["sched"])
        state = c["state"]
        print(f"resumed after epoch {state['epoch']}")
    elif a.init:  # retrain from an earlier network instead of from scratch
        net.load_state_dict(torch.load(a.init, map_location=dev)["net"])
        print(f"starting from {a.init}")

    def loss_of(split):
        fa, fb, t = data[split]
        net.eval()
        total = 0.0
        with torch.no_grad():
            for i in range(0, len(t), 65536):
                p = torch.sigmoid(net(fa[i:i + 65536], fb[i:i + 65536]))
                total += float(((p - t[i:i + 65536]) ** 2).sum())
        return total / max(1, len(t))

    fa, fb, t = data["train"]
    print(f"{dev}: {len(t)} training positions, {len(data['val'][2])} validation, hidden {a.hidden}")
    while state["epoch"] < a.epochs and state["bad"] < a.patience:
        net.train()
        perm = torch.randperm(len(t), device=dev)
        t0, total = time.time(), 0.0
        for i in range(0, len(t), a.batch):
            idx = perm[i:i + a.batch]
            p = torch.sigmoid(net(fa[idx], fb[idx]))
            loss = ((p - t[idx]) ** 2).mean()
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
            net.clip()
            total += loss.item() * len(idx)
        val = loss_of("val")
        sched.step(val)
        state["epoch"] += 1
        state["history"].append({"epoch": state["epoch"], "train": total / len(t), "val": val,
                                 "lr": opt.param_groups[0]["lr"], "seconds": round(time.time() - t0, 1)})
        if val < state["best"] - 1e-7:
            state["best"], state["bad"] = val, 0
            torch.save({"net": net.state_dict(), "hidden": a.hidden}, os.path.join(run, "best.pt"))
        else:
            state["bad"] += 1
        tmp = ck + ".tmp"  # write then rename: a crash never leaves a half-written checkpoint
        torch.save({"net": net.state_dict(), "opt": opt.state_dict(), "sched": sched.state_dict(), "state": state}, tmp)
        os.replace(tmp, ck)
        print(f"epoch {state['epoch']}: train {total / len(t):.6f}  val {val:.6f}  "
              f"({time.time() - t0:.0f} s)", flush=True)
    net.load_state_dict(torch.load(os.path.join(run, "best.pt"), map_location=dev)["net"])
    info = {"dataset": manifest["version"], "dataset_dir": os.path.abspath(a.dataset), "hidden": a.hidden,
            "seed": a.seed, "lr": a.lr, "batch": a.batch, "weight_decay": a.weight_decay, "init": a.init,
            "best_val": state["best"], "test": loss_of("test"), "history": state["history"]}
    json.dump(info, open(os.path.join(run, "train.json"), "w"), indent=1)
    print(f"best validation loss {state['best']:.6f}, test loss {info['test']:.6f} -> {run}")
    export(run)


def quantised(run):
    import torch
    c = torch.load(os.path.join(run, "best.pt"), map_location="cpu")
    sd, h = c["net"], c["hidden"]
    ftw = np.round(sd["ft.weight"][:PAD].numpy() * QA).astype(np.int16)
    ftb = np.round(sd["ftb"].numpy() * QA).astype(np.int16)
    ow = np.round(sd["out.weight"][0].numpy() * QB).astype(np.int16)
    ob = int(round(float(sd["out.bias"][0]) * QA * QB))
    return h, ftw, ftb, ow, ob


def export(run):
    h, ftw, ftb, ow, ob = quantised(run)
    path = os.path.join(run, "kestrel.nnue")
    with open(path, "wb") as f:
        f.write(b"KNN1" + struct.pack("<i", h) + ftw.astype("<i2").tobytes() + ftb.astype("<i2").tobytes()
                + ow.astype("<i2").tobytes() + struct.pack("<i", ob))
    params = ftw.size + ftb.size + ow.size + 1
    print(f"exported {path}: 768 -> {h} x 2 -> 1, {params} parameters")


def embed(path, out):
    """Write the network as a C header; engine.c includes it as its default network."""
    b = open(path, "rb").read()
    h = struct.unpack("<i", b[4:8])[0]
    w = np.frombuffer(b[8:-4], "<i2")
    if b[:4] != b"KNN1" or w.size != (768 + 3) * h:
        sys.exit(f"{path} is not a Kestrel network")
    name = os.path.splitext(os.path.basename(path))[0]
    rows = (", ".join(map(str, w[i:i + 20])) for i in range(0, w.size, 20))
    with open(out, "w") as f:
        f.write(f"/* Built-in network {name} (768 -> {h} x 2 -> 1), written by: training/nnue.py embed {os.path.basename(path)}\n"
                f"   Do not edit. Weights: features [768][{h}], feature biases [{h}], output [{2 * h}]. */\n"
                f'#define NN_DEFAULT_NAME "{name}"\n#define NN_DEFAULT_H {h}\n'
                f"#define NN_DEFAULT_OB {struct.unpack('<i', b[-4:])[0]}\n"
                "static const int16_t nn_default_w[] = {\n" + ",\n".join(rows) + "\n};\n")
    print(f"wrote {out}: network {name}, {h} hidden units")


def int_eval(q, epd):
    """The engine's integer arithmetic, in numpy."""
    h, ftw, ftb, ow, ob = q
    fa, fb = features(epd)
    acc = [np.clip(ftb.astype(np.int32) + ftw[f].astype(np.int32).sum(0), 0, QA) for f in (fa, fb)]
    s = ob + int((acc[0] * ow[:h]).sum()) + int((acc[1] * ow[h:]).sum())
    v = s * SCALE // (QA * QB) if s >= 0 else -(-s * SCALE // (QA * QB))  # C division truncates toward zero
    return max(-10000, min(10000, v))


def cmd_check(a):
    q = quantised(a.run)
    epds = [line.rsplit(" | ", 1)[0] for line in open(os.path.join(a.dataset, "test.txt")).read().splitlines()[:a.n]]
    # positions reached by playing moves exercise the engine's incremental updates (captures, castling, e.p.)
    cmds = [f"setoption name EvalFile value {os.path.abspath(os.path.join(a.run, 'kestrel.nnue'))}"]
    cmds += [f"position fen {e} 0 1\neval" for e in epds]
    games = ["e2e4 d7d5 e4d5 g8f6 f1b5 c7c6 d5c6 b7c6 b5c6 b8c6 g1f3 c8g4 e1g1 e7e5 d2d4 e5d4 c2c4 d4c3 b1c3",
             "e2e4 a7a6 e4e5 d7d5 e5d6 c7c5 d6e7 f8e7 b1c3 g8f6 d2d4 e8g8 c1g5 h7h6 d1d2 b8c6 e1c1 c5d4 a2a3 d4c3",
             "a2a4 b7b5 a4b5 a7a6 b5a6 c8b7 a6b7 b8c6 b7a8q d8a8 h2h4 g7g5 h4g5 h7h6 g5h6 e7e6 h6h7 e6e5 h7g8n"]
    import chess
    for g in games:
        b = chess.Board()
        for i, m in enumerate(g.split()):
            b.push_uci(m)
            cmds.append(f"position startpos moves {' '.join(g.split()[:i + 1])}\neval")
            epds.append(b.epd())
    out = subprocess.run([a.engine], input="\n".join(cmds) + "\nquit\n", capture_output=True, text=True).stdout
    got = [int(line.split()[1]) for line in out.splitlines() if line.startswith("eval ")]
    bad = [(e, x, int_eval(q, e)) for e, x in zip(epds, got) if x != int_eval(q, e)]
    if len(got) != len(epds) or bad:
        print(f"MISMATCH: {len(bad)} of {len(epds)}", bad[:5], out.splitlines()[:3])
        sys.exit(1)
    print(f"ok: engine and trainer agree on all {len(epds)} positions")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("train")
    c.add_argument("dataset")
    c.add_argument("--out", help="run directory (default: nets/<timestamp> next to the datasets)")
    c.add_argument("--hidden", type=int, default=128)
    c.add_argument("--epochs", type=int, default=30)
    c.add_argument("--patience", type=int, default=3, help="stop after this many epochs without a better val loss")
    c.add_argument("--lr", type=float, default=1e-3)
    c.add_argument("--batch", type=int, default=16384)
    c.add_argument("--weight-decay", type=float, default=0.0)
    c.add_argument("--seed", type=int, default=1)
    c.add_argument("--init", help="best.pt of an earlier network to continue from")
    c.add_argument("--resume", action="store_true", help="continue --out after an interruption")
    c.add_argument("--cpu", action="store_true")
    c.add_argument("--threads", type=int, default=0)
    c = sub.add_parser("export")
    c.add_argument("run")
    c = sub.add_parser("check")
    c.add_argument("run")
    c.add_argument("dataset")
    c.add_argument("--engine", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "kestrel"))
    c.add_argument("--n", type=int, default=300)
    c = sub.add_parser("embed")
    c.add_argument("net")
    c.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "nnue_default.h"))
    a = p.parse_args(argv)
    if a.cmd == "train":
        cmd_train(a)
    elif a.cmd == "export":
        export(a.run)
    elif a.cmd == "embed":
        embed(a.net, a.out)
    else:
        cmd_check(a)


if __name__ == "__main__":
    main()
