#!/usr/bin/env python3
"""Train and test the level 2 models on the recorded runs. Writes results/ml/ and ml/model/.

Runs, never windows, are split: 0-5 train, 6-7 validation (thresholds, early stopping, choice of model), 8-9 test.
Three programs are only ever used for the final test: a miner written from scratch, a miner hidden beside
a Node.js server, and an honest batch job. Miners without a pool earn nobody anything and look like any
other calculation, so they are not trained on, only reported."""
import collections
import gzip
import json
import pathlib
import sys

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import features as F

ROOT = pathlib.Path(__file__).resolve().parents[1]
RESULTS, MODEL = ROOT / "results" / "ml", ROOT / "ml" / "model"
HELD_OUT = ("unseen", "unseen-mixed")
OFFLINE = ("xmrig-bench", "other-miner")
FAMILY = {"xmrig-pool": "xmrig", "xmrig-slow50": "xmrig", "xmrig-slow25": "xmrig", "xmrig-slow10": "xmrig", "mixed": "xmrig"}
SPLIT = {**{r: "train" for r in range(6)}, 6: "validation", 7: "validation", 8: "test", 9: "test"}
VERDICT_WINDOWS, NEEDED = 6, 4   # the live rule: at least 4 of 6 windows
LOG = []


def say(text=""):
    print(text, flush=True)
    LOG.append(text)


def load():
    runs = []
    for path in sorted((ROOT / "ml" / "data").glob("*.json.gz")):
        run = json.load(gzip.open(path))
        for w in run["windows"]:
            w["at"] = 10.0  # bpftrace's timer is exact; in round 1 the clock beside it was not
        run["x"] = np.array([F.vector(f) for f in F.run_features(run["windows"])])
        run["split"] = ("offline" if run["workload"] in OFFLINE else
                        "held out" if run["workload"] in ("own-miner", "mixed-node", "batch") else SPLIT[run["run"]])
        runs.append(run)
    return runs


def stack(runs):
    return (np.concatenate([r["x"] for r in runs]),
            np.concatenate([np.full(len(r["x"]), r["mining"]) for r in runs]))


def weights(runs):
    """Every workload counts the same, and so do mining and not mining."""
    kinds = collections.Counter(r["workload"] for r in runs)
    classes = collections.Counter(r["mining"] for r in {r["workload"]: r for r in runs}.values())
    w = np.concatenate([np.full(len(r["x"]), 1 / kinds[r["workload"]] / classes[r["mining"]]) for r in runs])
    return w / w.mean()


# --- the three models; each returns a function from one run's features to one score per window
def logistic(train, val, verbose=False):
    model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, alpha=1 / 0.3))
    x, y = stack(train)
    model.fit(x, y, logisticregression__sample_weight=weights(train))
    return model, lambda x: model.predict_proba(x)[:, 1]


def trees(train, val, verbose=False):
    x, y = stack(train)
    model = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.06, max_leaf_nodes=8, min_samples_leaf=15,
                                           l2_regularization=1.0, max_features=0.3, early_stopping=False, random_state=1)
    model.fit(x, y, sample_weight=weights(train))
    if verbose:
        vx, vy = stack(val)
        stages = zip(model.staged_predict_proba(x), model.staged_predict_proba(vx))
        for n, (a, b) in enumerate(stages, 1):
            if n in (1, 10, 25, 50, 100, 150, 200):
                say(f"  round {n:3d}: train loss {log_loss(y, a):.4f} accuracy {(a.argmax(1) == y).mean():.4f} | "
                    f"validation loss {log_loss(vy, b):.4f} accuracy {(b.argmax(1) == vy).mean():.4f}")
    return model, lambda x: model.predict_proba(x)[:, 1]


def lstm(train, val, verbose=False, epochs=60, patience=12):
    import torch
    torch.manual_seed(1)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    x, _ = stack(train)
    mean, std = x.mean(0), x.std(0) + 1e-6

    def tensor(runs):
        return torch.tensor(np.stack([(r["x"] - mean) / std for r in runs]).clip(-8, 8), dtype=torch.float32, device=device)

    class Net(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.lstm = torch.nn.LSTM(x.shape[1], 32, num_layers=2, dropout=0.2, batch_first=True)
            self.out = torch.nn.Linear(32, 1)

        def forward(self, seq):
            return self.out(self.lstm(seq)[0]).squeeze(-1)

    net = Net().to(device)
    net.mean, net.std = mean, std
    optimiser = torch.optim.Adam(net.parameters(), lr=2e-3, weight_decay=1e-3)
    loss_of = torch.nn.BCEWithLogitsLoss(reduction="none")
    data = {}
    for name, runs in (("train", train), ("val", val)):
        seq = tensor(runs)
        y = torch.tensor([r["mining"] for r in runs], dtype=torch.float32, device=device)[:, None].expand(-1, seq.shape[1])
        w = torch.tensor(weights(runs).reshape(len(runs), -1), dtype=torch.float32, device=device)
        data[name] = (seq, y, w)
    best, state, since = 9e9, None, 0
    for epoch in range(1, epochs + 1):
        net.train()
        seq, y, w = data["train"]
        for batch in torch.randperm(len(seq), device=device).split(16):
            optimiser.zero_grad()
            (loss_of(net(seq[batch]), y[batch]) * w[batch]).mean().backward()
            optimiser.step()
        net.eval()
        with torch.no_grad():
            shown = {}
            for name, (seq, y, w) in data.items():
                out = net(seq)
                shown[name] = (float((loss_of(out, y) * w).mean()), float(((out > 0) == y.bool()).float().mean()))
        improved = shown["val"][0] < best - 1e-4
        if improved:
            best, since = shown["val"][0], 0
            state = {k: v.clone() for k, v in net.state_dict().items()}
        else:
            since += 1
        if verbose and (epoch in (1, 2, 3, 5) or epoch % 10 == 0 or since == patience):
            say(f"  epoch {epoch:2d}/{epochs}: train loss {shown['train'][0]:.4f} accuracy {shown['train'][1]:.4f} | "
                f"validation loss {shown['val'][0]:.4f} accuracy {shown['val'][1]:.4f}")
        if since == patience:
            if verbose:
                say(f"  stopped at epoch {epoch}; kept the best one, epoch {epoch - patience}")
            break
    net.load_state_dict(state)
    net.eval()

    def score(x):
        with torch.no_grad():
            return torch.sigmoid(net(tensor([{"x": x}])))[0].cpu().numpy()
    return net, score


# --- judging
def choose_threshold(score, val):
    """Halfway between the innocent and the mining scores where they separate; otherwise as strict as
    needed to keep every innocent validation run below the live 4-of-6 rule."""
    innocent = [score(r["x"]) for r in val if not r["mining"]]
    for t in np.arange(0.5, 0.991, 0.01):
        if not any(verdict(s, t) for s in innocent):
            return float(round(t, 2))
    return 0.99


def verdict(scores, threshold):
    """Would any 60-second look at this run have called it mining?"""
    hits = (scores >= threshold).astype(int)
    return any(hits[i:i + VERDICT_WINDOWS].sum() >= NEEDED for i in range(max(1, len(hits) - VERDICT_WINDOWS + 1)))


def judge(score, threshold, runs):
    """Per workload: windows called mining, runs called mining."""
    table = collections.OrderedDict()
    for r in sorted(runs, key=lambda r: (-r["mining"], r["group"], r["workload"])):
        s = score(r["x"])
        row = table.setdefault(r["workload"], {"mining": r["mining"], "windows": 0, "flagged": 0, "runs": 0, "called": 0})
        row["windows"] += len(s)
        row["flagged"] += int((s >= threshold).sum())
        row["runs"] += 1
        row["called"] += int(verdict(s, threshold))
    return table


def summary(table):
    def rate(kind, a, b):
        rows = [r for r in table.values() if r["mining"] == kind]
        return sum(r[a] for r in rows), sum(r[b] for r in rows)
    tp, pos = rate(1, "flagged", "windows")
    fp, neg = rate(0, "flagged", "windows")
    rtp, rpos = rate(1, "called", "runs")
    rfp, rneg = rate(0, "called", "runs")
    accuracy = (tp + neg - fp) / max(1, pos + neg)
    return (f"window accuracy {accuracy:.4f}, miners found {tp}/{pos} windows and {rtp}/{rpos} runs, "
            f"false alarms {fp}/{neg} windows and {rfp}/{rneg} runs")


def show(table):
    for name, r in table.items():
        say(f"    {name:13s} {'mining  ' if r['mining'] else 'innocent'}  windows called mining {r['flagged']:3d}/{r['windows']:<3d}"
            f"  runs {r['called']}/{r['runs']}")


def export(net, score, threshold, runs):
    """Save the LSTM as ONNX, which holds only numbers and cannot run code when loaded, unlike a pickle.
    Scaling is part of the saved model, so the scorer cannot get it wrong."""
    import warnings

    import onnxruntime
    import torch
    warnings.filterwarnings("ignore")

    class Whole(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.net = net.cpu()
            self.register_buffer("mean", torch.tensor(net.mean, dtype=torch.float32))
            self.register_buffer("std", torch.tensor(net.std, dtype=torch.float32))

        def forward(self, windows):
            return torch.sigmoid(self.net(((windows - self.mean) / self.std).clamp(-8, 8)[None]))[0]

    MODEL.mkdir(parents=True, exist_ok=True)
    before = [score(r["x"]) for r in runs]
    torch.onnx.export(Whole().eval(), (torch.zeros(6, len(F.NAMES)),), str(MODEL / "model.onnx"), dynamo=False,
                      input_names=["windows"], output_names=["scores"], opset_version=17,
                      dynamic_axes={"windows": {0: "n"}, "scores": {0: "n"}})
    session = onnxruntime.InferenceSession(str(MODEL / "model.onnx"), providers=["CPUExecutionProvider"])
    gap = max(float(np.abs(session.run(None, {"windows": r["x"].astype(np.float32)})[0] - b).max())
              for r, b in zip(runs, before))
    (MODEL / "model.json").write_text(json.dumps({"threshold": threshold, "features": F.NAMES}, indent=1))
    say(f"\nsaved ml/model/model.onnx, largest difference from the trained model {gap:.6f}")
    if gap > 0.01:
        raise SystemExit("the exported model gives other answers than the trained one")


MODELS = {"logistic": logistic, "trees": trees, "lstm": lstm}


def leave_one_out(build, runs):
    """How does this kind of model do on programs it has never met? Uses training and validation runs only."""
    tables = {}
    runs = [r for r in runs if r["split"] in ("train", "validation")]
    for family in dict.fromkeys(FAMILY.get(r["workload"], r["workload"]) for r in runs):
        inside = [r for r in runs if FAMILY.get(r["workload"], r["workload"]) != family]
        val = [r for r in inside if r["split"] == "validation"]
        _, score = build([r for r in inside if r["split"] == "train"], val)
        tables.update(judge(score, choose_threshold(score, val),
                            [r for r in runs if FAMILY.get(r["workload"], r["workload"]) == family]))
    return tables


def counts(table):
    def total(kind, key):
        return sum(r[key] for r in table.values() if r["mining"] == kind)
    return {"found": total(1, "called"), "miners": total(1, "runs"), "alarms": total(0, "called"), "innocent": total(0, "runs")}


def main():
    final = "final" in sys.argv     # without it, the held-out programs stay unopened
    runs = load()
    part = {s: [r for r in runs if r["split"] == s] for s in ("train", "validation", "test", "held out", "offline")}
    say(f"{len(runs)} runs, {sum(len(r['x']) for r in runs)} windows, {len(F.NAMES)} features; "
        + ", ".join(f"{s} {len(v)} runs" for s, v in part.items()))
    out, trained = {}, {}
    for name, build in MODELS.items():
        say(f"\n== {name}")
        model, score = build(part["train"], part["validation"], verbose=True)
        t = choose_threshold(score, part["validation"])
        trained[name] = (model, score, t)
        say(f"  threshold {t}; validation: " + summary(judge(score, t, part["validation"])))
        left_out = leave_one_out(build, runs)
        say("  each program left out of training in turn: " + summary(left_out))
        show(left_out)
        out[name] = {"threshold": t, "leave_one_out": left_out}

    # decided before the final test is opened: share of left-out miners found minus share of left-out innocents flagged
    def merit(name):
        c = counts(out[name]["leave_one_out"])
        return c["alarms"] / c["innocent"] - c["found"] / c["miners"]
    chosen = min(MODELS, key=merit)
    say(f"\nchosen: {chosen} (left-out miners found minus left-out innocents flagged: "
        + ", ".join(f"{n} {-merit(n):.2f}" for n in MODELS) + ")")
    out["chosen"] = chosen
    if final:
        for name, (model, score, t) in trained.items():
            say(f"\n== final test: {name}{'  <- chosen' if name == chosen else ''}")
            for title, key in (("programs seen in training", "test"), ("programs never seen", "held out"),
                               ("miners without a pool", "offline")):
                table = judge(score, t, part[key])
                say(f"  {title}: " + summary(table))
                show(table)
                out[name][key] = table
        if chosen != "lstm":
            raise SystemExit("only the LSTM has an export")
        export(*trained["lstm"], runs)
        RESULTS.mkdir(parents=True, exist_ok=True)
        (RESULTS / "training.txt").write_text("\n".join(LOG) + "\n")
        (RESULTS / "training.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    sys.exit(main())
